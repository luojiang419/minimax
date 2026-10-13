// Shared by the embedded clone page and the desktop cloud submit boundary.
export function cloudSourcePrompt(people, sourceDuration, outputDuration = 5) {
  let picture = 0;
  const definitions = people.map((person, index) => {
    const tags = (person.images || []).map(() => `<Picture ${++picture}>`);
    return `<Subject ${index + 1}> is the single target person defined by ${tags.join(', ')}. Keep this person's identity, face and clothing consistent throughout the video.`;
  });
  return `subject_definitions\n${definitions.join('\n')}\n<Video 1> is the trimmed source video. Use its visible action order, camera framing, timing and scene layout as the video reference. Replace source people with the target people defined by the pictures; do not copy the source people's identities or clothing.\n\nsummary\n[video editing] Render a full-color ${outputDuration}-second video with exactly ${people.length} target person(s). Retiming from the ${Number(sourceDuration).toFixed(2)}-second source clip should preserve its action order.\n\ndetailed_description\nPreserve coherent poses, contacts, occlusions and scene continuity. Keep each target identity stable across cuts. Do not add extra people or invented dialogue.\n\noverall_soundscape\nNatural ambient sound appropriate to the source scene.\n\nnon_diegetic_music\nN/A`;
}

// 纯文本模板；本地预览和云端提交共用，不调用视觉解析或翻译服务。
export function lightweightSourcePrompt(people, sourceDuration, outputDuration = sourceDuration, supplement = null) {
  let picture = 0;
  const retention = [];
  const definitions = people.map((person, index) => {
    const tags = (person.images || []).map(() => `<Picture ${++picture}>`);
    retention.push(`<Subject ${index + 1}>: fully_preserved — preserve the assigned face, hair, proportions and garment construction across all source shots, except for an explicit user appearance edit below.`);
    return `<Subject ${index + 1}> is ONE target actor defined by ${tags.join(', ')}. All views or portraits in a multiview sheet represent the SAME individual, never separate actors. ${tags[0]} is the primary identity and clothing reference; other images supplement unseen details. Bind this target to the source actor initially at screen ${person.position || 'center'}; follow that same actor through motion, occlusion and cuts even when actors cross.`;
  });
  definitions.push('<Video 1> is the trimmed source video to edit. It supplies the source action, framing, cut timing, camera movement, environment and physical contacts. Identity and clothing for the selected actors come exclusively from the assigned pictures. Unassigned people stay as shown in the source.');
  retention.push('<Video 1>: partially_preserved — replace only the position-bound actors; preserve action props, unassigned people, background, lighting, colors, camera trajectory and shot order.');
  const instruction = supplement?.text
    ? `\nUser instruction for ${supplement.target?.kind === 'subject' ? `<Subject ${supplement.target.subject_index}>` : 'the assigned target actors and scene'} (apply only to this edit; explicit appearance changes override the corresponding garment constraints above): ${supplement.text}` : '';
  return `subject_definitions
${definitions.join('\n')}

summary
[video editing] The target video is an edited version of <Video 1>. Produce a natural-color ${Number(outputDuration).toFixed(3)}-second video. Replace only the ${people.length} position-bound source actor(s) with the assigned targets. ${Number(sourceDuration) === Number(outputDuration) ? 'Keep the original action timing.' : `Retime the ${Number(sourceDuration).toFixed(3)}-second source to the requested duration while preserving relative action and cut timing.`}

retention_analysis
${retention.join('\n')}

detailed_description
[Shot 1] Start at the source opening composition, framing and body orientation. Apply the initial-position bindings once; keep the same actor assignment thereafter. Preserve the source actor's gaze, expression, body scale, gestures and physical contacts while rendering the new face, hair and clothing from the pictures. Never copy the reference-photo standing pose, background or collage layout.
Continue through all source shots in their original order. Preserve each visible cut and its relative timing, shot size, camera angle, camera movement and speed. Keep close-ups as close-ups and maintain the actor's orientation; do not insert shots or invert the body. Keep the assigned identity, collar, sleeve length, garment layers and material continuous across cuts.
Preserve source action props, including sunglasses, hats, microphones and tools, even when absent from the identity pictures. Keep grips, hand-to-prop contact, footsteps and gesture order. Respect source occlusions without revealing hidden body parts or changing the occluding object. Retain unassigned actors and bystanders.
Preserve the source background, lighting, colors, texture and effects. Match the replacement actor's illumination, contrast and perspective to each source shot. Keep natural hair and clothing edges without bright halos, hard outlines or artificial cutout seams. Do not introduce extra actors, dialogue or events.
End at the source final visible pose. These are semantic editing instructions interpreted by the generator; no mask or frame-level structural control is supplied.${instruction}

overall_soundscape
Natural ambient and movement sounds appropriate to the source scene. No invented speech; no claim of copying the original audio track.

non_diegetic_music
N/A`;
}
