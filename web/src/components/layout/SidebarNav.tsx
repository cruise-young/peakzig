import React, { useState } from 'react';
import { BarChart3, ListFilter, LogOut, MessageSquareQuote, MoreHorizontal, Settings2, ShieldCheck, UserRound } from 'lucide-react';
import { NavLink } from 'react-router-dom';
import { useAuth } from '../../contexts/AuthContext';
import { useAgentChatStore } from '../../stores/agentChatStore';
import { useUiLanguage } from '../../contexts/UiLanguageContext';
import type { UiTextKey } from '../../i18n/uiText';
import { cn } from '../../utils/cn';
import { ConfirmDialog } from '../common/ConfirmDialog';
import { StatusDot } from '../common/StatusDot';

type SidebarNavProps = {
  collapsed?: boolean;
  onNavigate?: () => void;
  variant?: 'default' | 'rail';
};

type NavItem = {
  key: string;
  labelKey: UiTextKey;
  to: string;
  icon: React.ComponentType<{ className?: string }>;
  exact?: boolean;
  badge?: 'completion';
};

const NAV_ITEMS: NavItem[] = [
  { key: 'discipline', labelKey: 'layout.nav.discipline', to: '/discipline', icon: ShieldCheck },
  { key: 'screening', labelKey: 'layout.nav.screening', to: '/', icon: ListFilter, exact: true },
  { key: 'chat', labelKey: 'layout.nav.chat', to: '/chat', icon: MessageSquareQuote, badge: 'completion' },
  { key: 'settings', labelKey: 'layout.nav.settings', to: '/settings', icon: Settings2 },
];

export const SidebarNav: React.FC<SidebarNavProps> = ({ collapsed = false, onNavigate, variant = 'default' }) => {
  const { authEnabled, logout } = useAuth();
  const { t } = useUiLanguage();
  const completionBadge = useAgentChatStore((state) => state.completionBadge);
  const [showLogoutConfirm, setShowLogoutConfirm] = useState(false);
  const navItems = NAV_ITEMS;
  const isRail = variant === 'rail';
  const itemBaseClass = cn(
    'group relative flex h-[var(--nav-item-height)] w-full items-center overflow-hidden border border-transparent text-sm leading-none text-secondary-text transition-all',
    isRail
      ? 'plutus-nav-item justify-start gap-4 rounded-none px-9'
      : collapsed
        ? 'justify-center rounded-2xl px-0'
        : 'gap-3 rounded-2xl px-[var(--nav-item-padding-x)]'
  );
  const itemInteractiveClass = cn(
    itemBaseClass,
    'hover:bg-[var(--nav-hover-bg)] hover:text-foreground'
  );
  const itemActiveClass = 'border-[var(--nav-active-border)] bg-[var(--nav-active-bg)] font-medium text-[hsl(var(--primary))]';
  const itemIconClass = 'h-5 w-5 shrink-0';
  const itemLabelClass = cn('truncate', isRail ? 'text-left text-[1rem] font-semibold' : '');

  return (
    <div className={cn('flex h-full flex-col', isRail ? 'plutus-nav-rail' : '')}>
      {isRail ? (
        <div className="plutus-nav-profile">
          <span className="plutus-nav-avatar">
            <UserRound className="h-6 w-6" />
          </span>
          <span className="min-w-0 flex-1">
            <strong>peakzig</strong>
            <em>Stock Research</em>
          </span>
          <button type="button" aria-label="更多导航操作">
            <MoreHorizontal className="h-4 w-4" />
          </button>
        </div>
      ) : (
        <div
          className={cn(
            'flex items-center',
            'mb-4 gap-2 px-1',
            collapsed ? 'justify-center' : ''
          )}
        >
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-primary-gradient text-[hsl(var(--primary-foreground))] shadow-[0_12px_28px_var(--nav-brand-shadow)]">
            <BarChart3 className="h-5 w-5" />
          </div>
          {!collapsed ? (
            <p className="min-w-0 truncate text-sm font-semibold text-foreground">peakzig</p>
          ) : null}
        </div>
      )}

      <nav className="flex flex-1 flex-col gap-1.5" aria-label={t('layout.mainNav')}>
        {navItems.map(({ key, labelKey, to, icon: Icon, exact, badge }) => {
          const label = t(labelKey);
          return (
          <NavLink
            key={key}
            to={to}
            end={exact}
            onClick={onNavigate}
            aria-label={label}
            className={({ isActive }) =>
              cn(
                itemInteractiveClass,
                isActive ? itemActiveClass : ''
              )
            }
          >
            {({ isActive }) => (
              <>
                <span className={cn('plutus-nav-icon', isActive ? 'text-[var(--nav-icon-active)]' : 'text-current')}>
                  <Icon className={itemIconClass} aria-hidden="true" />
                </span>
                {!collapsed ? <span className={itemLabelClass}>{label}</span> : null}
                {badge === 'completion' && completionBadge ? (
                  <StatusDot
                    tone="info"
                    data-testid="chat-completion-badge"
                    className={cn(
                      'absolute right-3 border-2 border-background shadow-[0_0_10px_var(--nav-indicator-shadow)]',
                      collapsed ? 'right-2 top-2' : ''
                    )}
                    aria-label={t('layout.newChatMessage')}
                  />
                ) : null}
              </>
            )}
          </NavLink>
        );
        })}

      </nav>

      {authEnabled ? (
        <button
          type="button"
          onClick={() => setShowLogoutConfirm(true)}
          className={cn(
            itemInteractiveClass,
            isRail ? 'mt-1.5' : 'mt-5'
          )}
        >
          <span className="plutus-nav-icon">
            <LogOut className={itemIconClass} aria-hidden="true" />
          </span>
          {!collapsed ? <span className={itemLabelClass}>{t('layout.logout')}</span> : null}
        </button>
      ) : null}

      <ConfirmDialog
        isOpen={showLogoutConfirm}
        title={t('layout.logoutTitle')}
        message={t('layout.logoutMessage')}
        confirmText={t('layout.logoutConfirm')}
        cancelText={t('common.cancel')}
        isDanger
        onConfirm={() => {
          setShowLogoutConfirm(false);
          onNavigate?.();
          void logout();
        }}
        onCancel={() => setShowLogoutConfirm(false)}
      />
    </div>
  );
};
