"""用户机位与镜头要求；Python与桌面共用同一份策略。"""
from functools import lru_cache
import json
from pathlib import Path
import re


@lru_cache(maxsize=1)
def policy() -> dict:
    return json.loads((Path(__file__).parent / 'prompt_rules/user-intent.json').read_text(encoding='utf-8'))


def visual_text(text: str) -> str:
    text = re.sub(r'((?:口播文案|口播|台词|对白|文案)\s*[:：]\s*)【.*?】', r'\1', text, flags=re.S)
    return re.sub(r'<d>.*?</d>', '', text, flags=re.S).casefold()


def positive_clauses(text: str) -> list[str]:
    parts = re.split(r'([.,;!?，。；！？\n])', visual_text(text))
    positive = []
    negative_list = False
    for index in range(0, len(parts), 2):
        part = parts[index]
        if re.search(r'\b(?:no|not|never|without)\b|不要|禁止|不得|不切', part):
            negative_list = True
        elif not (negative_list and re.fullmatch(policy()['negative_camera_list_item'], part.strip())):
            positive.append(part)
            negative_list = False
        if index + 1 < len(parts) and parts[index + 1] not in {',', '，'}:
            negative_list = False
    return positive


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
    if presenter_camera_request(request):
        return 'presenter'
    # Experimental short walking/stationary templates are not production defaults.
    return None


def presenter_camera_request(request: dict) -> bool:
    """Only the validated stationary, single-picture, full-body on-camera task."""
    brief = visual_text(request.get('prompt', ''))
    # Reuse the intent checks, not the old experimental 15-second routing limit.
    return (compact_stationary_request({**request, 'duration': 15})
            and request['manifest'][0].get('tag') == '<Picture 1>'
            and contains(brief, 'presenter_on_camera_terms')
            and contains(brief, 'presenter_full_body_terms')
            and contains(brief, 'presenter_single_subject_terms')
            and contains(brief, 'presenter_explicit_limit_terms')
            and contains(brief, 'presenter_micro_action_terms')
            and not contains(brief, 'presenter_silent_terms')
            and not any(contains(part, 'presenter_excluded_terms') for part in positive_clauses(brief)))


def _outside_dialogue(text: str, transform) -> str:
    return ''.join(part if part.startswith('<d>') else transform(part)
                   for part in re.split(r'(<d>.*?</d>)', text, flags=re.S))


def compile_presenter_camera(text: str, request: dict) -> str:
    """Compile camera invariants; never invent scene geometry or edit dialogue."""
    if not presenter_camera_request(request):
        return text
    contract = policy()['presenter_contract']
    fields = contract['fields']
    parts = re.split(r'(?m)^(' + '|'.join(fields) + r'):', text)
    if parts[1::2] != fields or text.count('<d>') != text.count('</d>'):
        return text
    sections = dict(zip(parts[1::2], parts[2::2]))
    visual = sections['detailed_description']
    if any(number != '1' for number in re.findall(r'\[Shot (\d+)\]', visual)):
        return text  # Quality repair must resolve invented scenes, not silently erase them.
    pairs = list(contract['normalizations'])
    brief = visual_text(request['prompt'])
    if not contains(brief, 'presenter_hand_terms'):
        pairs += contract['hand_normalizations']
    if not contains(brief, 'presenter_explicit_style_terms'):
        pairs += contract['style_normalizations']
    def normalize(value):
        for source, target in pairs:
            value = value.replace(source, target)
        return value
    sections = {name: _outside_dialogue(value, normalize).strip() for name, value in sections.items()}
    prefix = contract['prefix'].replace('{duration}', f"{request['duration']:g}")
    footer = contract['footer']
    visual = sections['detailed_description'].replace('[Shot 1]', '').strip()
    if visual.startswith(prefix):
        visual = visual[len(prefix):]
    if visual.endswith(footer):
        visual = visual[:-len(footer)]
    sections['detailed_description'] = '[Shot 1] ' + prefix + visual.strip() + footer
    if '<Subject 1>' not in sections['retention_analysis']:
        sections['retention_analysis'] = ('<Subject 1> (appears in [Shot 1]): fully_preserved - '
                                         'the referenced speaker identity and wardrobe.\n'
                                         + sections['retention_analysis'])
    return '\n\n'.join(f'{name}:\n{sections[name]}' for name in fields) + '\n'


def presenter_camera_issues(text: str, request: dict) -> list[str]:
    visual = text.split('detailed_description:', 1)[-1].split('overall_soundscape:', 1)[0]
    prose = ' '.join(positive_clauses(text))
    issues = []
    if 'the camera holds a static shot' not in prose or '(S1)' not in visual:
        issues.append('固定画内口播必须明确Static Shot与(S1)说话人')
    if re.search(r'voice[ -]?over|off-screen narration', prose):
        issues.append('用户要求画内嘴型口播，不能改成画外音')
    if re.search(r'\(S[2-9]\d*\)', visual):
        issues.append('单人画内口播不能增加其他说话人')
    if len(re.findall(r'\b[A-Za-z]+(?:-[A-Za-z]+)*\b', visual_text(visual))) > policy()['presenter_contract']['word_limit']:
        issues.append('固定画内口播正文过长，保留原话并精简重复画面约束')
    expected = re.search(r'(?:口播文案|口播|台词|对白|文案)\s*[:：]\s*【(.*?)】', request['prompt'], re.S)
    spoken = re.findall(r'<d>\[[^]]+\]\s*(.*?)</d>', text, re.S)
    if not spoken or text.count('<d>') != text.count('</d>'):
        issues.append('画内口播必须使用闭合的<d>语言标签段')
    elif expected and ''.join(part.strip() for part in spoken) != expected[1].strip():
        issues.append('用户原始口播与标点必须逐字保留')
    return issues


def camera_motion_issues(text: str, request: dict) -> list[str]:
    if static_requested(request.get('prompt', '')):
        return []
    clauses = positive_clauses(request.get('prompt', ''))
    prose = ' '.join(positive_clauses(text))
    return [rule['message'] for rule in policy()['camera_motion_contracts']
            if any(re.search(rule['request_pattern'], part) for part in clauses)
            and (not re.search(rule['required_pattern'], prose)
                 or (re.search(rule['conflict_pattern'], prose)
                     and not any(re.search(rule['allow_conflict_request_pattern'], part) for part in clauses)))]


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
        direction = compact_task+'_direction' if compact_task in {'walking', 'stationary', 'presenter'} and not source_edit else 'static_direction'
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
