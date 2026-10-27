"""用户机位与镜头要求；Python与桌面共用同一份策略。"""
from functools import lru_cache
import json
from pathlib import Path
import re


@lru_cache(maxsize=1)
def policy() -> dict:
    return json.loads((Path(__file__).parent / 'prompt_rules/user-intent.json').read_text(encoding='utf-8'))


def visual_text(text: str) -> str:
    return re.sub(r'<d>.*?</d>', '', text, flags=re.S).casefold()


def positive_clauses(text: str) -> list[str]:
    return [s for s in re.split(r'[.,;!?，。；！？\n]', visual_text(text))
            if not re.search(r'\b(?:no|not|never|without)\b|不要|禁止|不得|不切', s)]


def contains(text: str, key: str) -> bool:
    return any(term in text for term in policy()[key])


def static_requested(text: str) -> bool:
    text = visual_text(text)
    for term in policy()['static_negated']:
        text = text.replace(term, '')
    return contains(text, 'static') and not any(contains(part, 'motion_output') for part in positive_clauses(text))


def single_requested(text: str, *, source_edit: bool = False) -> bool:
    raw = visual_text(text)
    for term in policy()['single_negated']:
        raw = raw.replace(term, '')
    return contains(raw, 'single') or (
        not source_edit and static_requested(text)
        and not any(contains(part, 'cuts') for part in positive_clauses(text)))


def rules(text: str, *, source_edit: bool = False) -> str:
    locks = []
    if static_requested(text):
        locks.append('本次用户要求固定拍摄：最终正文必须明确全程固定机位、固定构图，不得增加相机运动。')
        locks.append(policy()['static_direction'])
    if single_requested(text, source_edit=source_edit):
        locks.append('本次只允许一个连续镜头[Shot 1]；不得添加[Shot 2]、产品插入特写、反打或转场。')
    return policy()['rules'] + '\n' + '\n'.join(locks)


def issues(text: str, brief: str, *, source_edit: bool = False) -> list[str]:
    problems = []
    clauses = positive_clauses(text)
    if static_requested(brief):
        if not static_requested(text):
            problems.append('未落实用户固定拍摄要求')
        if any(contains(part, 'motion_output') for part in clauses):
            problems.append('固定拍摄要求被新增运镜覆盖')
    if single_requested(brief, source_edit=source_edit):
        if any(number != '1' for number in re.findall(r'\[Shot (\d+)\]', text)) or any(contains(part, 'cuts_output') for part in clauses):
            problems.append('连续单镜头要求被新增切镜或转场覆盖')
    return problems
