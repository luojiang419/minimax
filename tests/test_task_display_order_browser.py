from pathlib import Path

from tests.test_shared_browser_workbench import install
from tests.test_image_studio_viewer_browser import expect

pytest_plugins = ('tests.test_image_studio_viewer_browser',)


def test_running_tasks_stay_above_waiting_and_history(studio):
    page, _, data, errors, _ = install(studio)
    data['jobs'] = [
        dict(id='done-new',status='done',created_at=100),
        dict(id='queued-next',status='queued',created_at=105,queue_node='B',submission_sequence=3),
        dict(id='running-second',status='running',created_at=99,queue_node='B',submission_sequence=2),
        dict(id='running-first',status='running',created_at=98,queue_node='B',submission_sequence=1),
    ]
    page.locator('.dock [data-target="workbench"]').click()
    expect(page.locator('.task-card')).to_have_count(4)
    assert page.locator('.task-card').evaluate_all('rows=>rows.map(row=>row.dataset.jobId)') == [
        'running-first','running-second','queued-next','done-new']
    data['jobs'][3]['status'] = 'done'
    data['jobs'][1]['status'] = 'running'
    page.reload()
    page.locator('.dock [data-target="workbench"]').click()
    expect(page.locator('.task-card')).to_have_count(4)
    assert page.locator('.task-card').evaluate_all('rows=>rows.map(row=>row.dataset.jobId)') == [
        'running-second','queued-next','done-new','running-first']
    out=Path(__file__).resolve().parents[1]/'outputs/task-display-order'
    out.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(out/'running-first.png'))
    assert not errors,errors
