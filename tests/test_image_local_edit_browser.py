"""用真实工作台页面验证局部编辑交互和任务状态。"""
import base64
import io
import re
from pathlib import Path

from PIL import Image

from tests.test_image_studio_viewer_browser import expect, image, open_page

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
OUT = Path(__file__).resolve().parents[1] / '.tmp/local-edit-validation'


def gesture(page, locator, first, last):
    box = locator.bounding_box()
    page.mouse.move(box['x'] + first[0]*box['width'], box['y'] + first[1]*box['height'])
    page.mouse.down()
    page.mouse.move(box['x'] + last[0]*box['width'], box['y'] + last[1]*box['height'], steps=8)
    page.mouse.up()


def expect_centered_region(frame):
    frame.wait_for_function('''() => {
      const stage = document.querySelector('#localEditStage').getBoundingClientRect();
      const region = document.querySelector('.local-edit-resize-outline').getBoundingClientRect();
      const editor = document.querySelector('#localEditDetails').getBoundingClientRect();
      return Math.abs(region.left + region.width/2 - stage.left - stage.width/2) < 2
        && Math.abs((region.top + editor.bottom)/2 - stage.top - stage.height/2) < 2
        && editor.top - region.bottom > 8 && editor.bottom < stage.bottom;
    }''')


def test_local_editor_models_regions_and_workbench_fullscreen(studio):
    page, base, data, errors = studio
    identifier = 'a' * 32
    data['images'].insert(0, {**image('a', 110), 'id': identifier})
    payloads = []
    job = {'id':'local-job', 'status':'queued', 'phase':'queued', 'created_at':120,
           'size':'800x600', 'images':[], 'total':1, 'completed':0}

    def submit(route):
        payloads.append(route.request.post_data_json)
        data['jobs'].insert(0, job)
        route.fulfill(status=202, json=job)

    page.route('**/api/image-studio/local-edits', submit)
    page.route('**/api/node-info', lambda route: route.fulfill(json={'api':'minimax-compute-node','version':1}))
    page.goto(base + '/desktop/index.html')
    page.locator('.dock [data-target="image"]').click()
    frame = page.frame_locator('.image-studio-frame')
    expect(frame.locator('#localEdit')).to_be_enabled()
    assert frame.locator('#localEdit').evaluate("el=>el.nextElementSibling.id") == 'useReference'
    frame.locator('#localEdit').click()
    expect(frame.locator('#localEditImage')).to_be_visible()
    expect(frame.locator('#localEditDetails')).not_to_be_visible()
    expect(frame.locator('.local-edit-inspector #localEditPrompt')).to_have_count(0)
    expect(frame.locator('#localEditModel')).to_have_value('minimax-image')
    page.wait_for_function('document.querySelector("#minimax-plan").classList.contains("image-viewer-open")')
    full = page.locator('.image-studio-frame').bounding_box()
    assert full == {'x':0,'y':0,'width':1280,'height':820}
    assert frame.locator('#localEditBack').bounding_box()['x'] > 1100
    run = frame.locator('#localEditRun')
    assert run.bounding_box()['x'] > 1100 and run.bounding_box()['y'] > 750
    art = frame.locator('#localEditArt')
    gesture(page, art, (.10, .15), (.36,.42))
    frame.locator('#localEditPrompt').fill('替换左上角')
    raw = page.request.get(base + '/test-image/b.png').body()
    frame.locator('#localEditReference').set_input_files([
        {'name':f'ref-{index}.png','mimeType':'image/png','buffer':raw} for index in (1,2)
    ])
    expect(frame.locator('#localEditReferences img')).to_have_count(2)
    frame.locator('#localEditModel').select_option('qwen-image-2.1')
    expect(run).to_be_disabled()
    expect(frame.locator('#localEditReferences img')).to_have_count(2)
    frame.locator('#localEditModel').select_option('zimage')
    expect(run).to_be_disabled()
    frame.locator('#localEditModel').select_option('minimax-image')
    frame.locator('#localEditAdd').click()
    expect(frame.locator('#localEditDetails')).not_to_be_visible()
    frame.locator('[data-edit-tool=paint]').click()
    gesture(page, art, (.65,.60), (.86,.70))
    frame.locator('[data-edit-tool=erase]').click()
    gesture(page, art, (.80,.67), (.84,.69))
    frame.locator('#localEditUndo').click()
    frame.locator('#localEditRedo').click()
    frame.locator('#localEditPrompt').fill('修改右下角')
    expect(frame.locator('#localEditLabels button')).to_have_count(2)
    OUT.mkdir(exist_ok=True, parents=True)
    page.screenshot(path=str(OUT/'workbench-editor.png'))
    run.click()
    expect(frame.locator('#localEditStatus')).to_contain_text('等待')
    payload, = payloads
    assert payload['model'] == 'minimax-image' and payload['source_image_id'] == identifier
    assert [region['prompt'] for region in payload['regions']] == ['替换左上角','修改右下角']
    assert len(payload['regions'][0]['references']) == 2
    def decode(region):
        return Image.open(io.BytesIO(base64.b64decode(region['mask'].split(',')[1]))).convert('L')
    first, second = [decode(region) for region in payload['regions']]
    assert first.size == second.size == (800,600)
    assert first.getpixel((150,150)) == 255 and first.getpixel((500,150)) == 0
    assert second.getpixel((535,367)) > 200 and second.getpixel((655,408)) < 20
    job.update(status='completed', phase='completed', completed=1, images=[image('b',130)])
    expect(frame.locator('#localEditCompare')).to_be_visible(timeout=10000)
    expect(frame.locator('#localEditImage')).to_have_attribute('src', base + '/test-image/b.png')
    frame.locator('#localEditCompare').click()
    expect(frame.locator('#localEditImage')).to_have_attribute('src', base + '/test-image/a.png')
    frame.locator('#localEditBack').click()
    page.wait_for_function('!document.querySelector("#minimax-plan").classList.contains("image-viewer-open")')
    expect(frame.locator('#preview')).to_have_attribute('src', base + '/test-image/b.png')
    assert not errors, errors


def test_local_editor_web_mobile_controls_and_draft(studio):
    page, frame, _, errors = open_page(studio)
    page.set_viewport_size({'width':390, 'height':720})
    frame.locator('#localEdit').click()
    expect(frame.locator('#localEditImage')).to_be_visible()
    button = frame.locator('#localEditRun').bounding_box()
    assert button['x'] + button['width'] <= 390 and button['y'] > 655
    assert frame.locator('#localEditDialog').evaluate('el=>el.clientWidth===el.scrollWidth')
    expect(frame.locator('#localEditDetails')).not_to_be_visible()
    expect(frame.locator('.local-edit-inspector #localEditDetails')).to_have_count(0)
    frame.get_by_role('button',name='移除待标定的修改点 1').click()
    expect(frame.locator('#localEditCount')).to_have_text('0/8')
    gesture(page, frame.locator('#localEditArt'), (.22,.22), (.53,.46))
    editor = frame.locator('#localEditDetails')
    expect(editor).to_have_class('local-edit-details is-anchored')
    editor.evaluate('element=>Promise.all(element.getAnimations().map(a=>a.finished))')
    panel = editor.bounding_box()
    assert 0 <= panel['x'] <= panel['x'] + panel['width'] <= 390
    assert panel['y'] + panel['height'] < button['y']
    frame.locator('#localEditPrompt').fill('保留这份草稿')
    frame.locator('#localEditBack').click()
    frame.locator('#localEdit').click()
    expect(frame.locator('#localEditPrompt')).to_have_value('保留这份草稿')
    initial_scale = int(frame.locator('#localEditScale').inner_text().strip('%'))
    frame.get_by_role('button', name='1 保留这份草稿').click()
    expect_centered_region(frame)
    assert int(frame.locator('#localEditScale').inner_text().strip('%')) > initial_scale
    assert not errors, errors


def test_selection_highlights_and_anchors_editor_with_bezier_motion(studio):
    page, frame, _, errors = open_page(studio)
    frame.locator('#localEdit').click()
    expect(frame.locator('#localEditImage')).to_be_visible()
    frame.evaluate('''() => {
      window.selectionAnimations = [];
      const animate = Element.prototype.animate;
      Element.prototype.animate = function (keyframes, options) {
        if (['localEditDetails','localEditFade','localEditMask'].includes(this.id)) {
          window.selectionAnimations.push({id:this.id, easing:options.easing, duration:options.duration});
        }
        return animate.call(this, keyframes, options);
      };
    }''')
    art = frame.locator('#localEditArt')
    editor = frame.locator('#localEditDetails')
    gesture(page, art, (.13,.16), (.39,.35))
    frame.locator('#localEditPrompt').fill('左上区域保持原造型')
    expect(editor).to_have_class('local-edit-details is-anchored')
    editor.evaluate('element=>Promise.all(element.getAnimations().map(a=>a.finished))')
    assert editor.evaluate('el=>el.parentElement.id') == 'localEditStage'
    box = art.bounding_box()
    assert 6 < editor.bounding_box()['y'] - (box['y'] + box['height']*.35) < 22
    alpha = frame.locator('#localEditMask').evaluate('''canvas => {
      const ctx = canvas.getContext('2d');
      return [[.24,.27],[.90,.10]].map(([x,y]) =>
        ctx.getImageData(Math.floor(canvas.width*x), Math.floor(canvas.height*y), 1, 1).data[3]);
    }''')
    assert alpha[0] < 45 and alpha[1] > 100
    frame.locator('#localEditZoomOut').click()
    box = art.bounding_box()
    assert 6 < editor.bounding_box()['y'] - (box['y'] + box['height']*.35) < 22
    stage = frame.locator('#localEditStage').bounding_box()
    page.mouse.move(stage['x']+20, stage['y']+30)
    page.mouse.down(button='middle')
    page.mouse.move(stage['x']+46, stage['y']+47, steps=4)
    page.mouse.up(button='middle')
    box = art.bounding_box()
    assert 6 < editor.bounding_box()['y'] - (box['y'] + box['height']*.35) < 22
    frame.locator('#localEditFit').click()

    frame.locator('#localEditAdd').click()
    gesture(page, art, (.59,.69), (.83,.89))
    frame.locator('#localEditPrompt').fill('右下区域独立修改')
    editor.evaluate('element=>Promise.all(element.getAnimations().map(a=>a.finished))')
    box = art.bounding_box()
    assert 6 < editor.bounding_box()['y'] - (box['y'] + box['height']*.89) < 22
    assert editor.bounding_box()['y'] + editor.bounding_box()['height'] <= 820
    expect(frame.locator('#localEditConnector')).to_be_visible()
    assert frame.locator('#localEditConnector path').get_attribute('d').find(' C ') > 0
    assert frame.evaluate('window.selectionAnimations.some(a=>a.id==="localEditFade" && a.easing.startsWith("cubic-bezier"))')

    frame.locator('#localEditFold').click()
    expect(editor).not_to_be_visible()
    frame.locator('#localEditFit').click()
    box = art.bounding_box()
    fit_scale = int(frame.locator('#localEditScale').inner_text().strip('%'))
    page.mouse.click(box['x'] + box['width']*.25, box['y'] + box['height']*.24)
    expect(frame.locator('#localEditPrompt')).to_have_value('左上区域保持原造型')
    expect_centered_region(frame)
    assert int(frame.locator('#localEditScale').inner_text().strip('%')) > fit_scale
    assert frame.evaluate('''window.selectionAnimations.some(a => a.id === 'localEditFade'
      && a.duration === 580 && a.easing === 'cubic-bezier(.22, 1, .36, 1)')''')

    # 快速切换选区后再手动缩放，之前的动画不能继续覆盖手动视图。
    manual_scale = frame.evaluate('''() => {
      const regions = document.querySelector('#localEditRegions');
      regions.children[1].querySelector('button').click();
      regions.children[0].querySelector('button').click();
      document.querySelector('#localEditZoomOut').click();
      return document.querySelector('#localEditScale').textContent;
    }''')
    expect(frame.locator('.local-edit-stage')).not_to_have_class(re.compile('is-region-focused'))
    frame.locator('#localEditFade').evaluate('element=>Promise.all(element.getAnimations().map(a=>a.finished))')
    expect(frame.locator('#localEditScale')).to_have_text(manual_scale)

    before = frame.evaluate('window.selectionAnimations.length')
    page.emulate_media(reduced_motion='reduce')
    frame.locator('#localEditRegions button').nth(1).click()
    expect(frame.locator('#localEditPrompt')).to_have_value('右下区域独立修改')
    expect_centered_region(frame)
    assert frame.evaluate('window.selectionAnimations.length') == before
    page.emulate_media(reduced_motion='no-preference')
    frame.locator('#localEditFit').click()
    expect(frame.locator('#localEditScale')).to_have_text(f'{fit_scale}%')
    assert not errors, errors


def test_tool_rail_and_independent_layer_version_panels(studio):
    page, base, data, errors = studio
    source, older = data['images'][:2]
    older.update(local_edit={'source_image_id':'a','root_image_id':'a','regions':[
        {'prompt':'灯光','box':[80,80,230,230],'opacity':100},
        {'prompt':'色彩','box':[330,290,490,410],'opacity':100},
    ]})
    saved = {**image('c', 120), 'local_edit':{**older['local_edit'], 'kind':'图层合成',
                                            'layer_order':[{'index':1,'opacity':30}]}}
    composition_requests = []
    blob = page.request.get(base + '/test-image/c.png').body()
    page.route('**/local-edit-versions', lambda route: route.fulfill(json={'root_image_id':'a','versions':[older,source]}))

    def compose(route):
        body = route.request.post_data_json
        composition_requests.append(body)
        if body['save']:
            route.fulfill(json=saved)
        else:
            route.fulfill(content_type='image/png', body=blob)

    page.route('**/local-edit-composite', compose)
    _, frame, _, _ = open_page(studio)
    frame.locator('#localEdit').click()
    expect(frame.locator('#localEditImage')).to_be_visible()
    art = frame.locator('#localEditArt')
    stage = frame.locator('#localEditStage')
    assert frame.evaluate('''() => {
      const [left, stage, right] = ['localEditToolbar','localEditStage','localEditSidebar']
        .map(id => document.getElementById(id).getBoundingClientRect());
      return left.right <= stage.left + 1 && stage.right <= right.left + 1;
    }''')
    frame.locator('#localEditBack').press('o')
    expect(frame.locator('[data-edit-tool=ellipse]')).to_have_attribute('aria-pressed','true')
    gesture(page, art, (.16,.16), (.40,.40))
    frame.locator('#localEditPrompt').fill('椭圆范围的要求')
    canvas = frame.locator('#localEditMask')
    edge_and_center = canvas.evaluate('''canvas => {
      const ctx = canvas.getContext('2d');
      return [[.17,.17],[.28,.28]].map(([x,y]) =>
        ctx.getImageData(Math.floor(canvas.width*x), Math.floor(canvas.height*y), 1, 1).data[3]);
    }''')
    assert edge_and_center[0] > edge_and_center[1]
    frame.locator('#localEditTabLayers').click()
    expect(frame.locator('#localEditPaneLayers')).to_be_visible()
    frame.get_by_role('button', name='隐藏图层 1').click()
    expect(frame.locator('#localEditRun')).to_be_disabled()
    expect(frame.locator('#localEditDetails')).not_to_be_visible()
    frame.get_by_role('button', name='显示图层 1').click()
    expect(frame.locator('#localEditRun')).to_be_enabled()
    frame.locator('#localEditTabVersions').click()
    frame.get_by_role('button', name='生成版本 测试画面 b').click()
    expect(frame.locator('#localEditImage')).to_have_attribute('src',base+'/test-image/b.png')
    frame.locator('#localEditCompare').click()
    expect(frame.locator('#localEditImage')).to_have_attribute('src',base+'/test-image/a.png')
    frame.locator('#localEditTabLayers').click()
    frame.get_by_role('button', name='上移图层 2').click()
    frame.get_by_role('button', name='隐藏图层 1').click()
    frame.get_by_role('slider', name='图层 2 透明度').evaluate('el=>{el.value=30;el.dispatchEvent(new Event("change"));}')
    expect(frame.locator('#localEditSaveLayers')).to_be_enabled(timeout=8000)
    expect(frame.locator('#localEditImage')).to_have_attribute('src', re.compile('^blob:'))
    frame.locator('#localEditSaveLayers').click()
    expect(frame.locator('#localEditImage')).to_have_attribute('src',base+'/test-image/c.png')
    assert {'layers':[{'index':1,'opacity':30}], 'save':True} in composition_requests
    previous_width = stage.bounding_box()['width']
    frame.locator('#localEditCollapse').click()
    expect(frame.locator('#localEditSidebarBody')).not_to_be_visible()
    assert stage.bounding_box()['width'] > previous_width
    frame.locator('#localEditTabVersions').click()
    expect(frame.get_by_role('button',name='图层合成 测试画面 c')).to_be_visible()
    frame.locator('#localEditReturnDraft').click()
    expect(frame.locator('#localEditPrompt')).to_have_value('椭圆范围的要求')
    assert not errors, errors


def test_toolbar_labels_and_shortcuts_keep_separate_columns(studio):
    page, frame, _, errors = open_page(studio)
    frame.locator('#localEdit').click()
    expect(frame.locator('#localEditImage')).to_be_visible()
    session = page.context.new_cdp_session(page)
    for width, scale in ((1280,1), (820,1.25), (700,1.5)):
        session.send('Emulation.setDeviceMetricsOverride', {
            'width':width, 'height':820, 'deviceScaleFactor':scale, 'mobile':False,
        })
        problems = frame.evaluate('''() => [...document.querySelectorAll('#localEditToolbar button')].flatMap(button => {
          const icon = button.querySelector('.local-edit-tool-icon').getBoundingClientRect();
          const label = button.querySelector('.local-edit-tool-name');
          const name = label.getBoundingClientRect();
          const shortcut = button.querySelector('kbd')?.getBoundingClientRect();
          return name.left - icon.right >= 4 && label.scrollWidth <= label.clientWidth
            && (!shortcut || shortcut.left - name.right >= 4) ? [] : [button.ariaLabel];
        })''')
        assert not problems, (width, scale, problems)
    session.send('Emulation.clearDeviceMetricsOverride')
    page.set_viewport_size({'width':390,'height':720})
    tool = frame.get_by_role('button', name='椭圆选区', exact=True)
    expect(tool.locator('.local-edit-tool-icon')).to_be_visible()
    expect(tool.locator('.local-edit-tool-name')).not_to_be_visible()
    assert not errors, errors


def test_resize_updates_the_submitted_mask_and_click_focus(studio):
    page, _, data, errors = studio
    submitted = []

    def accept(route):
        submitted.append(route.request.post_data_json)
        job = {'id':'resized-job', 'status':'queued', 'phase':'queued', 'images':[], 'total':1, 'completed':0}
        data['jobs'].append(job)
        route.fulfill(status=202, json=job)

    page.route('**/api/image-studio/local-edits', accept)
    _, frame, _, _ = open_page(studio)
    frame.locator('#localEdit').click()
    expect(frame.locator('#localEditImage')).to_be_visible()
    art = frame.locator('#localEditArt')
    gesture(page, art, (.14,.19), (.35,.37))
    frame.locator('#localEditPrompt').fill('修改左边')
    handle = frame.locator('#localEditHandles [data-edge=se]')
    expect(handle).to_be_visible()
    expect(frame.locator('#localEditHandles button')).to_have_count(8)
    original = frame.locator('.local-edit-resize-outline').bounding_box()
    corner = handle.bounding_box()
    x = corner['x'] + corner['width']/2
    y = corner['y'] + corner['height']/2
    page.mouse.move(x,y)
    page.mouse.down()
    page.mouse.move(x+64,y+35,steps=8)
    page.mouse.up()
    changed = frame.locator('.local-edit-resize-outline').bounding_box()
    assert changed['width'] > original['width'] + 55
    assert changed['height'] > original['height'] + 27
    frame.locator('#localEditUndo').click()
    assert abs(frame.locator('.local-edit-resize-outline').bounding_box()['width'] - original['width']) < 3
    frame.locator('#localEditRedo').click()
    assert abs(frame.locator('.local-edit-resize-outline').bounding_box()['width'] - changed['width']) < 3

    frame.locator('#localEditAdd').click()
    gesture(page, art, (.62,.15), (.84,.33))
    frame.locator('#localEditPrompt').fill('修改右边')
    frame.locator('[data-edit-tool=paint]').click()
    box = art.bounding_box()
    page.mouse.click(box['x'] + box['width']*.24, box['y'] + box['height']*.29)
    expect(frame.locator('#localEditPrompt')).to_have_value('修改左边')
    expect(frame.locator('#localEditLabels button').first).to_have_attribute('aria-pressed','true')
    expect(handle).to_be_visible()
    frame.locator('#localEditRun').click()
    expect(frame.locator('#gallery [data-job-id="resized-job"]')).to_be_visible()
    left_mask = submitted[0]['regions'][0]['mask'].split(',')[1]
    with Image.open(io.BytesIO(base64.b64decode(left_mask))) as mask:
        assert mask.size == (800,600)
        assert mask.convert('L').getpixel((304,202)) == 255
        assert mask.convert('L').getpixel((303,239)) == 255
        assert mask.convert('L').getpixel((190,285)) == 0
    assert not errors, errors


def test_drag_moves_the_mark_and_submitted_masks_without_resizing(studio):
    page, _, data, errors = studio
    submitted = []

    def accept(route):
        submitted.append(route.request.post_data_json)
        job = {'id':'moved-job', 'status':'queued', 'phase':'queued', 'images':[], 'total':1, 'completed':0}
        data['jobs'].append(job)
        route.fulfill(status=202, json=job)

    page.route('**/api/image-studio/local-edits', accept)
    _, frame, _, _ = open_page(studio)
    frame.locator('#localEdit').click()
    expect(frame.locator('#localEditImage')).to_be_visible()
    art = frame.locator('#localEditArt')
    outline = frame.locator('.local-edit-resize-outline')
    marker = frame.locator('#localEditLabels button').first
    gesture(page, art, (.12,.16), (.32,.33))
    frame.locator('#localEditPrompt').fill('移动后仍保留这条要求')
    before = outline.bounding_box()
    x = before['x'] + before['width']/2
    y = before['y'] + before['height']/2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x+120, y+30, steps=6)
    preview = outline.bounding_box()
    assert abs(preview['x']-before['x']-120) < 2
    assert abs(preview['y']-before['y']-30) < 2
    assert abs(preview['width']-before['width']) < 2
    assert abs(preview['height']-before['height']) < 2
    assert 0 < marker.bounding_box()['x'] - preview['x'] < 20
    page.keyboard.press('Escape')
    page.mouse.up()
    assert abs(outline.bounding_box()['x']-before['x']) < 2

    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x+120, y+30, steps=6)
    page.mouse.up()
    assert abs(outline.bounding_box()['x']-preview['x']) < 2
    expect(frame.locator('#localEditPrompt')).to_have_value('移动后仍保留这条要求')
    frame.locator('#localEditUndo').click()
    assert abs(outline.bounding_box()['x']-before['x']) < 2
    frame.locator('#localEditRedo').click()
    assert abs(outline.bounding_box()['x']-preview['x']) < 2

    # 从编号拖走贴边的画笔标定，原先被边界裁掉的像素不会出现在新位置。
    frame.locator('#localEditAdd').click()
    frame.locator('[data-edit-tool=paint]').click()
    box = art.bounding_box()
    page.mouse.click(box['x'] + 4, box['y'] + box['height']*.45)
    frame.locator('#localEditPrompt').fill('保留贴边画笔的形状')
    badge = frame.locator('#localEditLabels button').nth(1).bounding_box()
    x = badge['x'] + badge['width']/2
    y = badge['y'] + badge['height']/2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x+180, y-24, steps=6)
    page.mouse.up()
    expect(frame.locator('#localEditStatus')).to_have_text('已移动选区')
    frame.locator('#localEditRun').click()
    expect(frame.locator('#gallery [data-job-id="moved-job"]')).to_be_visible()

    def read_mask(region):
        content = base64.b64decode(region['mask'].split(',')[1])
        with Image.open(io.BytesIO(content)) as mask:
            return mask.convert('L')

    first, second = [read_mask(region) for region in submitted[0]['regions']]
    assert first.getpixel((140,150)) == 0
    assert first.getpixel((275,165)) == 255
    left, _, right, _ = second.getbbox()
    assert left > 150 and 17 <= right-left <= 24
    assert not errors, errors


def test_delete_key_removes_only_the_selected_mark_and_leaves_text_editing_intact(studio):
    page, frame, _, errors = open_page(studio)
    page.emulate_media(reduced_motion='reduce')
    frame.locator('#localEdit').click()
    expect(frame.locator('#localEditImage')).to_be_visible()
    art = frame.locator('#localEditArt')
    prompt = frame.locator('#localEditPrompt')
    count = frame.locator('#localEditCount')
    gesture(page, art, (.15,.16), (.32,.32))
    prompt.fill('左边的修改要求')
    frame.locator('#localEditAdd').click()
    gesture(page, art, (.62,.15), (.80,.31))
    prompt.fill('右边的修改要求')
    prompt.press('Home')
    prompt.press('Delete')
    expect(prompt).to_have_value('边的修改要求')
    expect(count).to_have_text('2/8')

    box = art.bounding_box()
    page.mouse.click(box['x']+box['width']*.22, box['y']+box['height']*.23)
    expect(frame.locator('#localEditStage')).to_be_focused()
    expect(prompt).to_have_value('左边的修改要求')
    page.keyboard.down('Delete')
    page.keyboard.down('Delete')
    page.keyboard.up('Delete')
    expect(count).to_have_text('1/8')
    expect(prompt).to_have_value('边的修改要求')
    page.keyboard.press('Control+z')
    expect(count).to_have_text('2/8')
    expect(prompt).to_have_value('左边的修改要求')
    expect(frame.locator('#localEditLabels button').first).to_have_attribute('aria-pressed', 'true')
    assert not errors, errors
