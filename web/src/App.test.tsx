import type React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';

const setCurrentRoute = vi.fn();

vi.mock('./contexts/AuthContext', () => ({
  AuthProvider: ({ children }: { children: React.ReactNode }) => children,
  useAuth: () => ({
    authEnabled: false,
    loggedIn: true,
    isLoading: false,
    loadError: null,
    refreshStatus: vi.fn(),
  }),
}));

vi.mock('./contexts/UiLanguageContext', () => ({
  UiLanguageProvider: ({ children }: { children: React.ReactNode }) => children,
  useUiLanguage: () => ({ t: (key: string) => key }),
}));

vi.mock('./stores/agentChatStore', () => ({
  useAgentChatStore: Object.assign(vi.fn(), {
    getState: () => ({ setCurrentRoute }),
  }),
}));

vi.mock('./components/common', () => ({
  ApiErrorAlert: () => <div>api error</div>,
  Shell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

vi.mock('./components/layout/RouteBoundary', async () => {
  const { Outlet } = await import('react-router-dom');
  return {
    PageLoadingFallback: () => <div>loading</div>,
    RouteOutletBoundary: () => <Outlet />,
    StandaloneRouteBoundary: ({ children }: { children: React.ReactNode }) => children,
  };
});

vi.mock('./components/stock-detail/StockDetailModalHost', () => ({
  StockDetailModalHost: () => <div data-testid="stock-detail-host" />,
}));

vi.mock('./pages/StockScreeningPage', () => ({ default: () => <div>screening page</div> }));
vi.mock('./pages/ChatPage', () => ({ default: () => <div>chat page</div> }));
vi.mock('./pages/SettingsPage', () => ({ default: () => <div>settings page</div> }));
vi.mock('./pages/LoginPage', () => ({ default: () => <div>login page</div> }));
vi.mock('./pages/NotFoundPage', () => ({ default: () => <div>not found page</div> }));

describe('peakzig routes', () => {
  beforeEach(() => {
    setCurrentRoute.mockClear();
  });

  it('uses screening as the home route', async () => {
    window.history.pushState({}, '', '/');
    render(<App />);

    expect(await screen.findByText('screening page')).toBeInTheDocument();
    expect(setCurrentRoute).toHaveBeenCalledWith('/');
  });

  it('keeps ask-stock as the second application route', async () => {
    window.history.pushState({}, '', '/chat');
    render(<App />);

    expect(await screen.findByText('chat page')).toBeInTheDocument();
    expect(setCurrentRoute).toHaveBeenCalledWith('/chat');
  });

  it('exposes the shared settings workspace', async () => {
    window.history.pushState({}, '', '/settings');
    render(<App />);

    expect(await screen.findByText('settings page')).toBeInTheDocument();
    expect(setCurrentRoute).toHaveBeenCalledWith('/settings');
  });

  it('does not expose removed plutus feature routes', async () => {
    window.history.pushState({}, '', '/portfolio');
    render(<App />);

    await waitFor(() => expect(screen.getByText('not found page')).toBeInTheDocument());
    expect(screen.queryByText('screening page')).not.toBeInTheDocument();
  });
});
