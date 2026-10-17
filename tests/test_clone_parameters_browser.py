"""克隆参数浮层的外部点击、贝塞尔收起及动画中重新展开。"""
from pathlib import Path

from tests.test_image_studio_viewer_browser import expect

pytest_plugins = ('tests.test_background_submission_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/clone-parameters-validation'


def test_parameters_outside_dismiss_and_bezier_animation(page):
    current, base, errors = page
    current.route('**/api/**', lambda route: route.fulfill(json={
        'items': [], 'paused': False, 'models': {},
        'resolutions': ['0.2MP 16:9 - 608x352'],
        'settings': {'steps': 20, 'seed': '', 'upscale': False, 'depth_model': 'small', 'depth_mode': 'portrait'},
    }))
    current.goto(base + '/clone-center/index.html')
    current.wait_for_function('window.__cloneState')
    panel = current.locator('#generationParameters')
    toggle = current.locator('#parametersToggle')
    current.evaluate("""() => {
      const panel=document.querySelector('#generationParameters'), animate=panel.animate.bind(panel);
      window.__parameterAnimations=[];
      panel.animate=(frames,options)=>{window.__parameterAnimations.push(options);return animate(frames,options);};
    }""")
    toggle.click()
    current.wait_for_function("!document.querySelector('#generationParameters').getAnimations().length")
    expect(panel).to_be_visible()
    current.locator('#steps').fill('23')
    current.locator('#upscale').check()
    panel.click(position={'x': 3, 'y': 3})
    assert toggle.get_attribute('aria-expanded') == 'true'
    OUT.mkdir(parents=True, exist_ok=True)
    current.locator('.workspace').screenshot(path=str(OUT / 'expanded.png'))

    viewport = current.locator('#dropzone').bounding_box()
    current.mouse.click(viewport['x'] + viewport['width'] - 8, viewport['y'] + viewport['height'] - 8)
    assert toggle.get_attribute('aria-expanded') == 'false'
    timing = current.evaluate('window.__parameterAnimations.at(-1)')
    assert timing['duration'] == 240
    assert timing['easing'] == 'cubic-bezier(.22,1,.36,1)'
    assert panel.evaluate('el => el.inert')
    current.wait_for_function("document.querySelector('#generationParameters').hidden")
    current.locator('.workspace').screenshot(path=str(OUT / 'collapsed.png'))

    # 动画尚未结束就反向操作，旧回调不能把新展开的浮层隐藏。
    toggle.click()
    current.locator('.pagehead h1').click()
    toggle.click()
    current.wait_for_function("!document.querySelector('#generationParameters').getAnimations().length")
    expect(panel).to_be_visible()
    assert toggle.get_attribute('aria-expanded') == 'true'
    assert current.locator('#steps').input_value() == '23'
    assert current.locator('#upscale').is_checked()
    assert not panel.evaluate('el => el.inert')

    # 降低动态效果的系统偏好使用即时收起。
    current.emulate_media(reduced_motion='reduce')
    current.locator('.pagehead h1').click()
    assert panel.evaluate('el => el.hidden && el.getAnimations().length === 0')
    toggle.click()
    expect(panel).to_be_visible()
    toggle.click()
    expect(panel).to_be_hidden()
    assert not errors, errors
