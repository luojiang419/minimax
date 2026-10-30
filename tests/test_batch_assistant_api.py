"""批量文档请求保留完整上下文，同时不放宽普通聊天的原有限制。"""
import io
import json
import pytest
from app import browser_settings


def test_batch_document_messages_preserve_responses_context(monkeypatch,tmp_path):
    seen=[]
    def upstream(request,**_kwargs):
        seen.append(json.loads(request.data))
        return io.BytesIO(b'{"output":[{"content":[{"type":"output_text","text":"{}"}]}]}')
    monkeypatch.setattr(browser_settings.urllib.request,'urlopen',upstream)
    text='这是一段包含图片用途与生成需求的文档。'*2500
    messages=[{'role':'user','content':text[start:start+6000]} for start in range(0,len(text),6000)]
    request={'baseUrl':'https://example.com/v1','apiKey':'test-key','apiType':'OpenAI Responses API','model':'test','messages':messages}
    with pytest.raises(ValueError,match='过长'):
        browser_settings.assistant_request('chat_assistant_api',{'request':request},tmp_path)
    assert not seen
    request['purpose']='batch-reference-plan'
    assert browser_settings.assistant_request('chat_assistant_api',{'request':request},tmp_path)=='{}'
    assert seen[0]['input']==messages
