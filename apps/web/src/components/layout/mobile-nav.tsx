import { useState, type ComponentType } from 'react';
import { Link } from 'react-router-dom';
import { Menu } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { cn } from '@/lib/utils';

type NavItem = { to: string; label: string; icon: ComponentType<{ className?: string }>; end: boolean };

export function MobileNav({
  items,
  active,
}: {
  items: readonly NavItem[];
  active: (to: string, end: boolean) => boolean;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="lg:hidden">
      <Button variant="outline" size="icon" aria-label="Abrir navegação" onClick={() => setOpen(true)}>
        <Menu aria-hidden="true" />
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent aria-describedby={undefined} className="left-auto right-0 top-0 h-dvh w-[min(20rem,calc(100%-2rem))] max-w-sm translate-x-0 translate-y-0 rounded-none border-y-0 border-r-0 p-5">
          <DialogTitle>Navegação principal</DialogTitle>
          <nav aria-label="Navegação principal" className="mt-4 flex flex-col gap-1">
            {items.map((item) => {
              const Icon = item.icon;
              return (
                <Link
                  key={item.to}
                  to={item.to}
                  onClick={() => setOpen(false)}
                  aria-current={active(item.to, item.end) ? 'page' : undefined}
                  className={cn(
                    'inline-flex items-center gap-3 rounded-lg px-3 py-3 text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                    active(item.to, item.end) ? 'bg-surface-2 text-foreground' : 'text-muted hover:bg-surface-2/60 hover:text-foreground',
                  )}
                >
                  <Icon className="size-4" aria-hidden="true" />
                  {item.label}
                </Link>
              );
            })}
          </nav>
        </DialogContent>
      </Dialog>
    </div>
  );
}
