"""P2-T4 — field spreadsheet writers (fields_xlsx / fields_csv).

Anchor: "Nome: José da Silva" + "CPF: 123.456.789-00" produce A1=`Nome`,
B1=`CPF`, A2=`José da Silva`, B2=`123.456.789-00` (text) in the xlsx, and
`Nome;CPF\\r\\nJosé da Silva;123.456.789-00\\r\\n` with BOM in excel_br CSV.
"""
from __future__ import annotations

import io
import zipfile

import pytest

from exports.base import ExportOptions
from exports.fields_writer import export_fields_csv, export_fields_xlsx


def _sample_fields(**overrides):
    base = [
        {
            "record_id": "rec_1",
            "page_number": 1,
            "label": "Nome",
            "value": "José da Silva",
            "value_type": "text",
            "confidence": 0.9,
            "separator": "colon",
            "normalized_key": "nome",
            "normalized_value": "José da Silva",
            "number_format": None,
            "reason_codes": ["same_line", "known_label"],
            "multiline": False,
            "line_index": 0,
            "record_order": 0,
            "section": None,
        },
        {
            "record_id": "rec_1",
            "page_number": 1,
            "label": "CPF",
            "value": "123.456.789-00",
            "value_type": "identifier",
            "confidence": 0.9,
            "separator": "colon",
            "normalized_key": "cpf",
            "normalized_value": "123.456.789-00",
            "number_format": "@",
            "reason_codes": ["same_line", "known_label"],
            "multiline": False,
            "line_index": 0,
            "record_order": 0,
            "section": None,
        },
    ]
    for item in base:
        item.update(overrides)
    return base


def _read_sheet(data: bytes, sheet: str):
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(data), data_only=True)
    return workbook[sheet]


def test_anchor_nome_cpf_xlsx():
    result = export_fields_xlsx(_sample_fields(), [], filename_base="formulario")
    assert result.filename == "formulario_campos.xlsx"
    sheet = _read_sheet(result.data, "Campos")
    assert sheet["A1"].value == "Nome"
    assert sheet["B1"].value == "CPF"
    assert sheet["A2"].value == "José da Silva"
    # The CPF is TEXT (identity values never become numbers, D2).
    assert sheet["B2"].value == "123.456.789-00"
    assert sheet["B2"].data_type == "s"
    # Detail + text sheets exist.
    names = _read_sheet(result.data, "Campos").parent.sheetnames
    assert "Campos (detalhe)" in names and "Texto" in names


def test_anchor_nome_cpf_csv_excel_br():
    result = export_fields_csv(_sample_fields(), [], filename_base="formulario")
    assert result.filename == "formulario_campos.csv"
    body = result.data.decode("utf-8-sig")
    assert body == "Nome;CPF\r\nJosé da Silva;123.456.789-00\r\n"


def test_csv_interoperable_profile():
    # D3: interoperable = comma, UTF-8 sem BOM, LF.
    options = ExportOptions(format="fields_csv", csv_profile="interoperable")
    result = export_fields_csv(_sample_fields(), [], options=options)
    body = result.data.decode("utf-8")
    assert body == "Nome,CPF\nJosé da Silva,123.456.789-00\n"


def test_two_records_two_rows():
    fields = _sample_fields()
    second = [dict(item, record_order=1, value=value) for item, value in zip(fields, ["Maria Souza", "987.654.321-00"])]
    result = export_fields_xlsx(fields + second, [])
    sheet = _read_sheet(result.data, "Campos")
    assert sheet["A3"].value == "Maria Souza"
    assert sheet["B3"].value == "987.654.321-00"


def test_repeated_label_gets_numbered_column():
    fields = _sample_fields()
    fields.append(
        {
            **fields[0],
            "label": "Nome (contato)",
            "value": "Secretária",
            "normalized_key": "nome_contato",
            "record_order": 0,
        }
    )
    headers, _rows = __import__(
        "exports.fields_table", fromlist=["wide_table"]
    ).wide_table(fields)
    assert "Nome" in headers and "Nome (contato)" in headers


def test_duplicate_label_in_one_record_gets_second_value_column():
    from exports.fields_table import wide_table

    fields = [
        dict(_sample_fields()[0], record_id="rec_1", record_order=0, value="José"),
        dict(_sample_fields()[0], record_id="rec_1", record_order=0, value="Maria"),
    ]

    headers, rows = wide_table(fields)

    assert headers == ["Nome", "Nome (2)"]
    assert rows == [["José", "Maria"]]


def test_xlsx_uses_confident_normalized_numeric_value_and_format():
    fields = [
        {
            **_sample_fields()[0],
            "value": "R$ 1.234,50",
            "value_type": "money",
            "normalized_value": "1.234,50",
            "number_format": '"R$" #,##0.00',
        }
    ]

    result = export_fields_xlsx(fields, [])
    cell = _read_sheet(result.data, "Campos")["A2"]

    assert cell.value == 1234.5
    assert cell.number_format == '"R$" #,##0.00'


def test_formula_value_is_neutralized():
    fields = [dict(_sample_fields()[0], value="=SOMA(A1:A2)")]
    result = export_fields_xlsx(fields, [])
    sheet = _read_sheet(result.data, "Campos")
    assert sheet["A2"].value == "=SOMA(A1:A2)"
    assert sheet["A2"].data_type == "s"


def test_long_value_truncated_with_warning():
    fields = [dict(_sample_fields()[0], value="x" * 40_000)]
    result = export_fields_xlsx([], [])
    # The TEXT sheet truncation path:
    pages = [{"page_number": 1, "text": "y" * 40_000}]
    result = export_fields_xlsx(fields, pages)
    assert any(w["code"] == "FIELD_VALUE_TRUNCATED" for w in result.warnings)
    sheet = _read_sheet(result.data, "Texto")
    assert len(str(sheet.cell(row=2, column=2).value)) == 32_767


def test_no_fields_still_produces_file_with_warning():
    result = export_fields_xlsx([], [])
    sheet = _read_sheet(result.data, "Campos")
    assert "Nenhum campo" in str(sheet["A1"].value)
    assert any(w["code"] == "NO_FIELDS_DETECTED" for w in result.warnings)
    result_csv = export_fields_csv([], [])
    assert result_csv.data


def test_csv_long_layout():
    """`layout: long` exports the detail sheet (D3)."""
    import csv as csv_module
    import io

    from exports.base import ExportOptions

    result = export_fields_csv(
        _sample_fields(),
        [],
        ExportOptions(format="fields_csv", csv_profile="interoperable", layout="long"),
    )
    body = result.data.decode("utf-8")
    rows = list(csv_module.reader(io.StringIO(body)))
    assert rows[0] == ["Registro", "Página", "Seção", "Campo", "Valor", "Tipo", "Confiança", "Separador"]
    assert any(row[:5] == ["1", "1", "", "Nome", "José da Silva"] for row in rows[1:])


def test_zip_container_not_used_for_fields():
    result = export_fields_csv(_sample_fields(), [])
    assert not zipfile.is_zipfile(io.BytesIO(result.data))
