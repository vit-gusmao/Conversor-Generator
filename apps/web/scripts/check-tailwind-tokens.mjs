import { readdir, readFile } from 'node:fs/promises';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../src/', import.meta.url));
const theme = await readFile(join(root, 'index.css'), 'utf8');
const themeColors = new Set([...theme.matchAll(/--color-([\w-]+)\s*:/g)].map((match) => match[1]));
const files = [];

async function walk(directory) {
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) await walk(path);
    else if (entry.name.endsWith('.tsx')) files.push(path);
  }
}

await walk(root);
const errors = [];
for (const file of files) {
  const source = await readFile(file, 'utf8');
  const name = relative(root, file);
  if (/#(?:[\da-f]{3,8})\b/i.test(source)) errors.push(`${name}: contains a hard-coded hex color`);

  for (const [, utility, token] of source.matchAll(/\b(bg|text|border|ring|outline)-((?:background|foreground|surface(?:-[\w]+)?|muted(?:-[\w]+)?|accent(?:-[\w]+)?|success(?:-[\w]+)?|warning(?:-[\w]+)?|danger(?:-[\w]+)?|info(?:-[\w]+)?))(?=\b|\/)/g)) {
    if (!themeColors.has(token)) errors.push(`${name}: ${utility}-${token} has no matching --color-${token} in @theme`);
  }
}

if (errors.length) {
  console.error(errors.join('\n'));
  process.exitCode = 1;
} else {
  console.log(`Checked ${files.length} TSX files: no hard-coded hex colors or missing referenced theme color tokens.`);
}
