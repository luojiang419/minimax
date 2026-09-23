import assert from 'node:assert/strict';
import { buildCloudPayload, cloudOptions, mapLocalResolution, normalizeCloudTask } from '../desktop-workbench/src/cloud-h3.js';

globalThis.FileReader = class {
  readAsDataURL(file) {
    this.result = `data:${file.type};base64,AAAA`;
    queueMicrotask(() => this.onload());
  }
};
const file = (name, type, size = 4) => ({name,type,size});

assert.equal(mapLocalResolution('0.2MP 16:9 - 608x352'), '480P|16:9');
assert.equal(mapLocalResolution('Square 512x512'), '768P|1:1');
assert.equal(cloudOptions().length, 30);

const references = await buildCloudPayload({prompt:'人物外观见 <Picture 1>，动作见 <Video 1>，声音见 <Audio 1>',
  resolution:'768P|16:9',duration:8,mode:'references',references:[
    {file:file('person.jpg','image/jpeg')},
    {file:file('motion.mp4','video/mp4'),video:true},
    {file:file('voice.mp3','audio/mpeg'),audio:true},
  ]});
assert.deepEqual(references.content.map(row => [row.type,row.role]), [
  ['text',undefined],['image_url','reference_image'],['video_url','reference_video'],['audio_url','reference_audio']]);
assert.equal(references.duration,8);
assert.equal(references.ratio,'16:9');

const frames = await buildCloudPayload({prompt:'首尾自然衔接',resolution:'1080P|9:16',duration:5,mode:'keyframes',
  frames:{first_frame:{file:file('first.jpg','image/jpeg')},last_frame:{file:file('last.png','image/png')}}});
assert.deepEqual(frames.content.slice(1).map(row => row.role), ['first_frame','last_frame']);
await assert.rejects(buildCloudPayload({prompt:'bad',resolution:'768P|16:9',duration:3.5,mode:'keyframes'}), /整数/);
assert.equal(normalizeCloudTask({task:{status:'succeeded',content:{url:'https://example.com/video.mp4'}}},{id:'a',status:'running'}).status,'done');
