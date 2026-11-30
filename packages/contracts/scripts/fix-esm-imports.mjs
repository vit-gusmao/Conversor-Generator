import { readdir, readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const outputDirectory = fileURLToPath(new URL('../dist/', import.meta.url));

async function fixImports(directory) {
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) {
      await fixImports(path);
      continue;
    }
    if (!entry.isFile() || !entry.name.endsWith('.js')) continue;
    const source = await readFile(path, 'utf8');
    const fixed = source.replace(
      /(\bfrom\s*|\bimport\s*)['"](\.{1,2}\/[^'"]+)['"]/g,
      (match, prefix, specifier) => /\.[cm]?[jt]sx?$/.test(specifier)
        ? match
        : `${prefix}'${specifier}.js'`,
    );
    if (fixed !== source) await writeFile(path, fixed, 'utf8');
  }
}

await fixImports(outputDirectory);
