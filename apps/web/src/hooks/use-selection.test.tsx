import { act, renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useSelection } from '@/hooks/use-selection';

describe('useSelection', () => {
  it('keeps selected ids across pages and supports page and shift-range selection', () => {
    const { result } = renderHook(() => useSelection());
    act(() => result.current.toggle('a', true, ['a', 'b', 'c']));
    act(() => result.current.toggle('c', true, ['a', 'b', 'c'], true));
    act(() => result.current.toggle('d', true, ['d', 'e']));
    expect(result.current.selectedIds.sort()).toEqual(['a', 'b', 'c', 'd']);
    act(() => result.current.selectPage(['d', 'e'], false));
    expect(result.current.selectedIds.sort()).toEqual(['a', 'b', 'c']);
  });
});
