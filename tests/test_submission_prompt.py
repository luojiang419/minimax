from unittest.mock import Mock

import pytest

import app.submission_prompt as module


@pytest.fixture
def optimizer(monkeypatch):
    monkeypatch.setattr(module, 'load_assistant_settings', lambda: {'enabled': True})
    monkeypatch.setattr(module, 'load_assistant_providers', lambda: [{'id': 'fixture'}])
    monkeypatch.setattr('app.workflow_center.Center.choices', lambda _: {'defaults': {'视频': 'default-author'}})
    optimize = Mock(return_value={'prompt': 'prepared by author rules', 'plan': {}, 'optimizer': {'source': 'assistant'}})
    monkeypatch.setattr(module, 'optimize_preferred_prompt', optimize)
    return optimize


@pytest.mark.parametrize('selected', [None, '__legacy__', 'custom-author'])
def test_old_submission_keeps_workflow_identity_and_seed(optimizer, selected):
    payload = {'prompt': '一只猫沿海边散步', 'seed': 42}
    if selected is not None:
        payload['workflow_id'] = selected
    result = module.prepare_submission_prompt(payload)
    request = optimizer.call_args.args[0]
    assert request['workflow_id'] == (selected or 'default-author')
    assert request['seed'] == 42
    assert result['prompt'] == 'prepared by author rules'
    assert result['prompt_plan']['assistant_submission']['source'] == 'assistant'


def test_prepared_submission_is_not_optimized_twice(optimizer):
    payload = {'prompt': '已经准备好的助手正文', 'assistant_prepared': True}
    assert module.prepare_submission_prompt(payload) is payload
    optimizer.assert_not_called()


def test_provider_failure_never_becomes_generation_success(optimizer):
    optimizer.return_value = {'prompt': 'raw', 'optimizer': {'source': 'passthrough', 'warning': 'provider unavailable'}}
    with pytest.raises(ValueError, match='provider unavailable'):
        module.prepare_submission_prompt({'prompt': '一只猫沿海边散步'})
