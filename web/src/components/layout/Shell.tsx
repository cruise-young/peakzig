import type React from 'react';
import { useEffect, useState } from 'react';
import { BarChart3, Bell, Menu } from 'lucide-react';
import { Outlet } from 'react-router-dom';
import { Drawer } from '../common/Drawer';
import { SidebarNav } from './SidebarNav';
import { cn } from '../../utils/cn';
import { ThemeToggle } from '../theme/ThemeToggle';
import { ThemeAccentPicker } from '../theme/ThemeAccentPicker';
import { UiLanguageToggle } from '../i18n/UiLanguageToggle';
import { useUiLanguage } from '../../contexts/UiLanguageContext';

type ShellProps = {
  children?: React.ReactNode;
};

export const Shell: React.FC<ShellProps> = ({ children }) => {
  const [mobileOpen, setMobileOpen] = useState(false);
  const collapsed = false;
  const { t } = useUiLanguage();

  useEffect(() => {
    if (!mobileOpen) {
      return undefined;
    }

    const handleResize = () => {
      if (window.innerWidth >= 1024) {
        setMobileOpen(false);
      }
    };

    window.addEventListener('resize', handleResize);
    return () => {
      window.removeEventListener('resize', handleResize);
    };
  }, [mobileOpen]);

  return (
    <div className={cn('min-h-screen bg-background text-foreground plutus-shell')}>
      <header className="plutus-app-topbar hidden lg:flex">
        <div className="plutus-topbar-brand" aria-label="peakzig">
          <span className="plutus-topbar-logo">
            <BarChart3 className="h-5 w-5" />
          </span>
          <span>peakzig</span>
        </div>

        <div className="plutus-topbar-actions">
          <ThemeAccentPicker />
          <UiLanguageToggle />
          <ThemeToggle />
          <button type="button" className="plutus-topbar-icon" aria-label="通知">
            <Bell className="h-5 w-5" />
            <span aria-hidden="true" />
          </button>
        </div>
      </header>

      <div className="pointer-events-none fixed inset-x-0 top-3 z-40 flex items-start justify-between px-3 lg:hidden">
        <button
          type="button"
          onClick={() => setMobileOpen(true)}
          className="pointer-events-auto inline-flex h-10 w-10 items-center justify-center rounded-xl border border-border/70 bg-card/85 text-secondary-text shadow-soft-card backdrop-blur-md transition-colors hover:bg-hover hover:text-foreground"
          aria-label={t('layout.openNav')}
        >
          <Menu className="h-5 w-5" />
        </button>
        <div className="pointer-events-auto flex items-center gap-2">
          <UiLanguageToggle />
          <ThemeToggle />
        </div>
      </div>

      <div className="plutus-shell-layout flex min-h-screen w-full px-0 pt-0 lg:pt-[92px]">
        <aside
          className={cn(
            'sticky top-3 z-40 hidden shrink-0 overflow-visible rounded-[1.5rem] border border-[var(--shell-sidebar-border)] bg-card/72 p-2.5 shadow-soft-card backdrop-blur-sm transition-[width] duration-200 lg:flex relative',
            'max-h-[calc(100vh-1.5rem)] self-start sm:top-4 sm:max-h-[calc(100vh-2rem)]',
            'plutus-sidebar',
            collapsed ? 'w-[64px]' : 'w-[250px]'
          )}
          aria-label={t('layout.desktopSidebar')}
        >
          <SidebarNav collapsed={collapsed} variant="rail" onNavigate={() => setMobileOpen(false)} />
        </aside>

        <main
          className={cn(
            'min-h-0 min-w-0 flex-1 pt-14 lg:pt-0 touch-pan-y',
            'lg:pl-3',
            'plutus-shell-main',
          )}
        >
          {children ?? <Outlet />}
        </main>
      </div>

      <Drawer
        isOpen={mobileOpen}
        onClose={() => setMobileOpen(false)}
        title={t('layout.navMenu')}
        width="max-w-xs"
        zIndex={90}
        side="left"
      >
        <SidebarNav onNavigate={() => setMobileOpen(false)} />
      </Drawer>
    </div>
  );
};
