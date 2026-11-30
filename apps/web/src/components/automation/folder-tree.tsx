import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { useFolderTree } from '@/hooks/use-folder-tree';

export function FolderTree({ rootId, onSelect }: { rootId: string; onSelect: (relativePath: string) => void }) {
  const [path, setPath] = useState('');
  const folders = useFolderTree(rootId, path);
  const parent = path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '';
  return <div className="space-y-2 rounded-lg border border-border p-3" aria-label="Navegador de pastas">
    <div className="flex flex-wrap gap-2">
      <Button type="button" size="sm" variant="outline" onClick={() => onSelect(path)}>Usar esta pasta</Button>
      {path ? <Button type="button" size="sm" variant="ghost" onClick={() => setPath(parent)}>Voltar</Button> : null}
      <span className="self-center text-xs text-muted">/{path}</span>
    </div>
    {folders.isError ? <p role="alert" className="text-sm text-danger">Não foi possível carregar as subpastas desta raiz autorizada.</p> : null}
    {folders.isLoading ? <p className="text-sm text-muted">Carregando pastas…</p> : null}
    <ul className="space-y-1">{(folders.data ?? []).map((folder) => <li key={folder.relative_path}>
      <button type="button" className="flex w-full items-center justify-between rounded px-2 py-1 text-left text-sm hover:bg-surface-2" onClick={() => setPath(folder.relative_path)}>
        <span>📁 {folder.name}</span><span className="text-xs text-muted">{folder.pdf_count_direct} PDFs{folder.has_children ? ' · subpastas' : ''}</span>
      </button>
    </li>)}</ul>
  </div>;
}
