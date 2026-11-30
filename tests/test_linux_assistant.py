import json
import struct
from types import SimpleNamespace

from app import linux_assistant as linux, local_assistant_models as models


def gguf(path, template, *, architecture='qwen35', name='Qwen3.5 27B', size_label='27B'):
    def string(value):
        raw=value.encode();return struct.pack('<Q',len(raw))+raw
    values=[('general.architecture',8,string(architecture)),('general.name',8,string(name)),
            ('general.size_label',8,string(size_label)),
            ('tokenizer.ggml.tokens',9,struct.pack('<IQ',8,3)+string('a')+string('b')+string('c')),
            ('general.file_type',4,struct.pack('<I',15)),
            ('tokenizer.chat_template',8,string(template))]
    raw=b'GGUF'+struct.pack('<IQQ',3,1,len(values))
    raw+=b''.join(string(key)+struct.pack('<I',kind)+value for key,kind,value in values)
    path.write_bytes(raw+b'\0'*(1024**2+1))
    return path


def test_public_hashed_model_is_used_without_copying_and_cached(tmp_path,monkeypatch):
    library=tmp_path/'public';library.mkdir()
    model=gguf(library/'opaque-hash','standard-template')
    monkeypatch.setattr(linux,'PUBLIC_ROOT',library)
    monkeypatch.setattr(linux,'MIN_MODEL_BYTES',1024)
    root=tmp_path/'node'
    rows=linux.models(root,models.gguf_info)
    row,=rows
    assert row['path']==str(model) and row['version']=='Q4_K_M'
    assert row['name']=='Qwen3.5 27B · Q4_K_M'
    assert not row['downloadable'] and not row['deletable'] and not row['managed_copy']
    config=root/'config/assistant-providers.json';config.parent.mkdir()
    config.write_text(json.dumps([{'baseUrl':'local://assistant','defaultModel':row['id']}]))
    monkeypatch.setattr(linux,'discover',lambda *args: (_ for _ in ()).throw(AssertionError('不应重新扫描')))
    assert linux.models(root,models.gguf_info)[0]['recommended']
    model.unlink()
    assert linux.models(root,models.gguf_info)==[]


def test_public_mmproj_hash_is_paired_and_old_cache_migrates(tmp_path,monkeypatch):
    library=tmp_path/'public';library.mkdir();root=tmp_path/'node'
    model=gguf(library/'model-hash','template',name='Qwen3.8-27B')
    with model.open('ab') as f:f.write(b'\0'*(2*1024**2))
    projector=gguf(library/'projector-hash','',architecture='clip',name='Qwen3.8-27B',size_label='461M')
    gguf(library/'other-projector','',architecture='clip',name='Qwen3.5-9B',size_label='461M')
    monkeypatch.setattr(linux,'PUBLIC_ROOT',library)
    monkeypatch.setattr(linux,'MIN_MODEL_BYTES',2*1024**2)
    cache=root/'outputs/runtime/linux-assistant-models.json';cache.parent.mkdir(parents=True)
    cache.write_text(json.dumps({'models':[]}))
    row,=linux.models(root,models.gguf_info)
    assert row['path']==str(model) and row['mmproj']==str(projector)
    assert row['supports_vision'] and row['vision_ready']
    assert models.vision_projector(row)==str(projector)
    assert len(json.loads(cache.read_text(encoding='utf-8'))['projectors'])==2
    assert not list(root.rglob('*.gguf'))
    monkeypatch.setattr(linux,'discover',lambda *args:(_ for _ in ()).throw(AssertionError('缓存不应重新扫描')))
    assert linux.models(root,models.gguf_info)[0]['mmproj']==str(projector)
    projector.unlink()
    assert not linux.models(root,models.gguf_info)[0]['vision_ready']


def test_quantization_after_tokenizer_and_forced_thinking_template(tmp_path):
    model=gguf(tmp_path/'hash',"{{ 'assistant\n<think>\n' }}")
    info=models.gguf_info(model)
    assert info['general.file_type']==15 and 'tokenizer.chat_template' not in info
    original=model.read_bytes()
    options=linux.runtime_options(tmp_path,model,models.gguf_info)
    assert options[0]=='--chat-template-file'
    from pathlib import Path
    assert 'assistant\n<think>\n</think>\n\n' in Path(options[1]).read_text()
    assert model.read_bytes()==original


def test_template_with_existing_thinking_switch_is_preserved(tmp_path):
    model=gguf(tmp_path/'hash',"{% if enable_thinking %}assistant\n<think>\n{% endif %}")
    assert linux.runtime_options(tmp_path,model,models.gguf_info)==[]


def test_linux_runtime_uses_native_cuda_device(tmp_path,monkeypatch):
    binary=tmp_path/'vendor/clone-llama/llama-server';binary.parent.mkdir(parents=True);binary.touch()
    monkeypatch.delenv('MINIMAX_LLAMA_SERVER',raising=False)
    monkeypatch.setattr(linux.subprocess,'run',lambda *args,**kwargs:SimpleNamespace(stdout='Available devices:\n  CUDA0: NVIDIA GeForce RTX 4090 (48508 MiB, 47000 MiB free)\n'))
    linux._device.cache_clear()
    result=linux.runtime(tmp_path)
    assert result['path']==str(binary) and result['device']=='CUDA0'
    assert result['require_gpu'] and result['device_name']=='NVIDIA GeForce RTX 4090'
