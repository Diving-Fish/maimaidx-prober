function maimaiCsv(records) {
  let text = "曲名,类别,难度,等级,定数,达成率,DX分数, DX Rating,FC,FS\n";
  for (const m of records) {
    const title = m.title.includes(",") ? `"${m.title}"` : m.title;
    text += [
      title, m.type, m.level_label, m.level, m.ds, m.achievements, m.dxScore, m.ra, m.fc, m.fs
    ].join(",") + "\n";
  }
  return text;
}

module.exports = maimaiCsv;
