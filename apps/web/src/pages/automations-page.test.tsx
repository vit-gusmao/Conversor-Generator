import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { AutomationsPage } from '@/pages/automations-page';

vi.mock('@/pages/schedules-page', () => ({
  SchedulesPage: () => <h1>Automações de pasta</h1>,
}));

describe('AutomationsPage', () => {
  it('exposes the folder automation list at the new route entry page', () => {
    render(<AutomationsPage />);
    expect(screen.getByRole('heading', { name: 'Automações de pasta' })).toBeInTheDocument();
  });
});
