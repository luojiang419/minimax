"""真实 FFmpeg 验证被错误命名的 M4A 转换为可解析 MP3，且不修改请求快照。"""
import base64
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from cloud_service.submission_media import AUDIO_LIMIT, SubmissionRejected, prepare_submission


class SubmissionMediaTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'needs FFmpeg')
    def test_mislabeled_m4a_is_transcoded_and_snapshot_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'voice.m4a'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:duration=1.2',
                            '-c:a','aac',str(source)],check=True,capture_output=True)
            original='data:audio/mpeg;base64,'+base64.b64encode(source.read_bytes()).decode()
            payload={'content':[{'type':'audio_url','audio_url':{'url':original},'role':'reference_audio'}]}
            prepared=prepare_submission(payload)
            self.assertEqual(payload['content'][0]['audio_url']['url'], original)
            converted=prepared['content'][0]['audio_url']['url']
            self.assertTrue(converted.startswith('data:audio/mpeg;base64,'))
            output=Path(directory)/'voice.mp3'
            output.write_bytes(base64.b64decode(converted.split(',',1)[1]))
            probe=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_name',
                                  '-of','json',str(output)],check=True,capture_output=True,text=True)
            result=json.loads(probe.stdout)
            self.assertEqual(result['streams'][0]['codec_name'],'mp3')
            self.assertGreater(float(result['format']['duration']),1.1)
            self.assertLess(float(result['format']['duration']),1.4)

    def test_no_audio_does_not_require_ffmpeg_or_fetch_remote_urls(self):
        for payload in ({'content':[{'type':'text','text':'hello'}]},
                        {'content':[{'type':'audio_url','audio_url':{'url':'https://example.test/voice.mp3'}}]}):
            with patch('cloud_service.submission_media.shutil.which',return_value=None):
                self.assertIs(prepare_submission(payload),payload)

    def test_invalid_audio_rejected_before_network_and_size_bounded(self):
        with patch('cloud_service.submission_media.shutil.which',return_value='ffmpeg'):
            for url in ['data:audio/mpeg;base64,!!','data:audio/mpeg,AAAA',
                        'data:audio/mpeg;base64,'+'A'*((AUDIO_LIMIT//3+1)*4)]:
                with self.subTest(header=url[:40]),self.assertRaises(SubmissionRejected):
                    prepare_submission({'content':[{'type':'audio_url','audio_url':{'url':url}}]})

    def test_invalid_container_rejected_without_exposing_stderr(self):
        payload={'content':[{'type':'audio_url','audio_url':{'url':'data:audio/mpeg;base64,AAAA'}}]}
        with patch('cloud_service.submission_media.shutil.which',return_value='ffmpeg'), \
             patch('cloud_service.submission_media.subprocess.run',return_value=subprocess.CompletedProcess([],1,stderr=b'private file data')):
            with self.assertRaisesRegex(SubmissionRejected,'无法读取参考音频') as caught:
                prepare_submission(payload)
            self.assertNotIn('private',str(caught.exception))

    @unittest.skipUnless(shutil.which('ffmpeg'), 'needs FFmpeg')
    def test_playlist_cannot_load_local_audio_files(self):
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'private.wav'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:duration=1.2',
                            str(source)],check=True,capture_output=True)
            playlist=f'#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXT-X-MEDIA-SEQUENCE:0\n#EXTINF:1.2,\n{source.as_posix()}\n#EXT-X-ENDLIST\n'
            url='data:audio/mpeg;base64,'+base64.b64encode(playlist.encode()).decode()
            with self.assertRaisesRegex(SubmissionRejected,'无法读取参考音频'):
                prepare_submission({'content':[{'type':'audio_url','audio_url':{'url':url}}]})


if __name__=='__main__':
    unittest.main()
