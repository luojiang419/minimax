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


def _compact_reference_request(request: dict) -> bool:
    assets = request.get('manifest', [])
    if (request.get('mode') != 'references' or request.get('duration') != 15
            or len(assets) != 1 or assets[0].get('kind') != 'Picture'
            or assets[0].get('role') in {'first_frame', 'last_frame'}):
        return False
    brief = request.get('prompt', '')
    if not static_requested(brief) or not single_requested(brief):
        return False
    return True


def compact_walking_request(request: dict) -> bool:
    if not _compact_reference_request(request):
        return False
    brief = request.get('prompt', '')
    clauses = positive_clauses(brief)
    if any(contains(part, 'compact_walk_secondary_actions') for part in clauses):
        return False
    for part in clauses:
        if not contains(part, 'compact_walk_actions'):
            continue
        route = part
        for source, target in policy()['compact_walk_normalizations']:
            route = route.replace(source, target)
        if any(0 <= route.find(start) < route.find(end)
               for start in policy()['compact_walk_starts'] for end in policy()['compact_walk_ends']):
            return True
    return False


def compact_stationary_request(request: dict) -> bool:
    if not _compact_reference_request(request):
        return False
    clauses = positive_clauses(request.get('prompt', ''))
    if any(contains(part, 'compact_stationary_motion') for part in clauses):
        return False
    return any(contains(part, 'compact_stationary_terms') for part in clauses)


def compact_camera_task(request: dict) -> str | None:
    if compact_walking_request(request):
        return 'walking'
    if compact_stationary_request(request):
        return 'stationary'
    return None


def compact_camera_issues(text: str) -> list[str]:
    visual = visual_text(text.split('detailed_description:', 1)[-1].split('overall_soundscape:', 1)[0])
    summary = visual_text(text.split('summary:', 1)[-1].split('retention_analysis:', 1)[0])
    problems = []
    words = '|'.join(re.escape(word) for word in policy()['compact_walk_disallowed_camera_words'])
    if re.search(r'\b(?:'+words+r')\b', visual+' '+summary):
        problems.append('相机约束须正向表达静态机位，不重复否定运镜词列表')
    if len(re.findall(r'\b[A-Za-z]+(?:-[A-Za-z]+)*\b', visual)) > policy()['compact_walk_visual_word_limit']:
        problems.append('简单固定镜头画面正文不得超过180英文词，保留用户动作与全部对白')
    if '<subject 1>' not in visual:
        problems.append('主画面演员首次出现必须引用<Subject 1>')
    return problems


def rules(text: str, *, source_edit: bool = False, compact_task: str | None = None) -> str:
    locks = []
    if static_requested(text):
        locks.append('本次用户要求固定拍摄：最终正文必须明确全程固定机位、固定构图，不得增加相机运动。')
        direction = compact_task+'_direction' if compact_task in {'walking', 'stationary'} and not source_edit else 'static_direction'
        locks.append(policy()[direction])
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
