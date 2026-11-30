import pytest

from config import Settings


def test_qwen35_9b_is_default_and_old_models_are_rejected():
    settings = Settings(_env_file=None)
    assert settings.assistant_enabled is True
    assert settings.assistant_model == "qwen3.5:9b-q4_K_M"
    assert settings.assistant_keep_alive == "0"
    assert settings.ocr_vlm_keep_alive == "0"
    assert settings.assistant_context_tokens == 4096
    assert settings.assistant_max_output_tokens == 2048
    assert settings.assistant_send_images is True
    assert settings.assistant_num_gpu is None
    assert settings.assistant_num_batch is None
    with pytest.raises(ValueError, match="ASSISTANT_MODEL_DEPRECATED"):
        Settings(_env_file=None, ASSISTANT_MODEL="qwen3.5:4b")
    with pytest.raises(ValueError, match="ASSISTANT_MODEL_DEPRECATED"):
        Settings(_env_file=None, EMBEDDING_MODEL="nomic-embed-text")


def test_assistant_context_override_is_bounded():
    with pytest.raises(ValueError):
        Settings(_env_file=None, ASSISTANT_CONTEXT_TOKENS=512)
    with pytest.raises(ValueError):
        Settings(_env_file=None, ASSISTANT_CONTEXT_TOKENS=65536)
    assert Settings(_env_file=None, ASSISTANT_CONTEXT_TOKENS=8192).assistant_context_tokens == 8192


def test_ollama_models_must_unload_after_each_request():
    with pytest.raises(ValueError):
        Settings(_env_file=None, ASSISTANT_KEEP_ALIVE="15m")
    with pytest.raises(ValueError):
        Settings(_env_file=None, OCR_VLM_KEEP_ALIVE="30m")


def test_assistant_gpu_layer_override_is_optional_and_bounded():
    assert Settings(_env_file=None).assistant_num_gpu is None
    assert Settings(_env_file=None, ASSISTANT_NUM_GPU=10).assistant_num_gpu == 10
    assert Settings(_env_file=None, ASSISTANT_NUM_GPU=0).assistant_num_gpu == 0
    with pytest.raises(ValueError):
        Settings(_env_file=None, ASSISTANT_NUM_GPU=-1)
    with pytest.raises(ValueError):
        Settings(_env_file=None, ASSISTANT_NUM_GPU=129)


def test_assistant_batch_size_override_is_optional_and_bounded():
    assert Settings(_env_file=None).assistant_num_batch is None
    assert Settings(_env_file=None, ASSISTANT_NUM_BATCH=128).assistant_num_batch == 128
    with pytest.raises(ValueError):
        Settings(_env_file=None, ASSISTANT_NUM_BATCH=0)
    with pytest.raises(ValueError):
        Settings(_env_file=None, ASSISTANT_NUM_BATCH=2049)
