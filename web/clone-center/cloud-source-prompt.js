// Shared by the embedded clone page and the desktop cloud submit boundary.
export function cloudSourcePrompt(people, sourceDuration, outputDuration = 5) {
  let picture = 0;
  const definitions = people.map((person, index) => {
    const tags = (person.images || []).map(() => `<Picture ${++picture}>`);
    return `<Subject ${index + 1}> is the single target person defined by ${tags.join(', ')}. Keep this person's identity, face and clothing consistent throughout the video.`;
  });
  return `subject_definitions\n${definitions.join('\n')}\n<Video 1> is the trimmed source video. Use its visible action order, camera framing, timing and scene layout as the video reference. Replace source people with the target people defined by the pictures; do not copy the source people's identities or clothing.\n\nsummary\n[video editing] Render a full-color ${outputDuration}-second video with exactly ${people.length} target person(s). Retiming from the ${Number(sourceDuration).toFixed(2)}-second source clip should preserve its action order.\n\ndetailed_description\nPreserve coherent poses, contacts, occlusions and scene continuity. Keep each target identity stable across cuts. Do not add extra people or invented dialogue.\n\noverall_soundscape\nNatural ambient sound appropriate to the source scene.\n\nnon_diegetic_music\nN/A`;
}
