// Runs the wallpaper's picture analysis (src/analysis.js) for parity.py analysis, in node.
// Usage: node parity_analysis.js <job.json>
// The job names the decoded RGB file of each picture and where to write the results; parity.py
// writes the job and reads the results back.
"use strict";

const fs = require("fs");
const path = require("path");
const A = require(path.join(__dirname, "src", "analysis.js"));

const job = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
for (const pic of job.pictures) {
  const rgb = fs.readFileSync(pic.rgb);
  const t0 = Date.now();
  const out = A.analyse(rgb, pic.width, pic.height, 3, pic.detail, pic.cell_px, job.tuning);
  const ms = Date.now() - t0;
  fs.writeFileSync(pic.out + ".texels", out.texels);
  const f = out.field.data;
  fs.writeFileSync(pic.out + ".field", Buffer.from(f.buffer, f.byteOffset, f.byteLength));
  fs.writeFileSync(
    pic.out + ".json",
    JSON.stringify({
      width: out.width,
      height: out.height,
      vanishing: out.vanishing,
      field: { width: out.field.width, height: out.field.height, info: out.field.info },
      ms,
    }),
  );
}
