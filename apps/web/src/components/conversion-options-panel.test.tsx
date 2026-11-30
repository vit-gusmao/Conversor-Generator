import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { ConversionOptionsPanel } from '@/components/conversion-options-panel';
import { defaultConversionOptions, defaultSpreadsheetOptions } from '@pdf2x/contracts';

describe('ConversionOptionsPanel', () => {
  it('updates output formats and CSV/text options through its change callback', () => {
    const onChange = vi.fn();
    render(<ConversionOptionsPanel value={defaultConversionOptions('pdf')} onChange={onChange} spreadsheetValue={defaultSpreadsheetOptions()} onSpreadsheetChange={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /opções de conversão/i }));
    fireEvent.click(screen.getByLabelText(/excel completo/i));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({
      target_formats: expect.not.arrayContaining(['xlsx']),
    }));
    fireEvent.change(screen.getByLabelText(/separador de página/i), { target: { value: 'marker' } });
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({
      text: expect.objectContaining({ page_separator: 'marker' }),
    }));
  });
});
