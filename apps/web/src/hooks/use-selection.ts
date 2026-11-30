import { useCallback, useState } from 'react';

export function useSelection() {
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [anchor, setAnchor] = useState<string | null>(null);

  const toggle = useCallback((id: string, checked: boolean, visibleIds: string[], extendRange = false) => {
    setSelected((current) => {
      const next = new Set(current);
      if (extendRange && anchor && visibleIds.includes(anchor) && visibleIds.includes(id)) {
        const start = visibleIds.indexOf(anchor);
        const end = visibleIds.indexOf(id);
        for (const rangeId of visibleIds.slice(Math.min(start, end), Math.max(start, end) + 1)) {
          if (checked) next.add(rangeId); else next.delete(rangeId);
        }
      } else if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
    setAnchor(id);
  }, [anchor]);

  const selectPage = useCallback((ids: string[], checked: boolean) => {
    setSelected((current) => {
      const next = new Set(current);
      for (const id of ids) checked ? next.add(id) : next.delete(id);
      return next;
    });
  }, []);

  const replace = useCallback((ids: string[]) => {
    setSelected(new Set(ids));
    setAnchor(ids[0] ?? null);
  }, []);

  const clear = useCallback(() => { setSelected(new Set()); setAnchor(null); }, []);

  return { selectedIds: [...selected], isSelected: (id: string) => selected.has(id), toggle, selectPage, replace, clear };
}
