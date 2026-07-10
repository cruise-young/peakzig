import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { SystemConfigItem } from '../../../types/systemConfig';
import { AI_API_PROVIDERS, AIConnectionModePanel } from '../AIConnectionModePanel';

function configItems(values: Record<string, string>): SystemConfigItem[] {
  return Object.entries(values).map(([key, value]) => ({
    key,
    value,
    rawValueExists: Boolean(value),
    isMasked: key.includes('API_KEY') && Boolean(value),
  }));
}

function changedValues(onChange: ReturnType<typeof vi.fn>) {
  return new Map(onChange.mock.calls.map(([key, value]) => [key, value]));
}

describe('AIConnectionModePanel', () => {
  it('keeps API providers in an extensible definition list', () => {
    expect(AI_API_PROVIDERS.map((provider) => provider.id)).toEqual(['deepseek', 'openai']);
  });

  it('renders local Codex mode without API credential fields', () => {
    render(
      <AIConnectionModePanel
        items={configItems({ GENERATION_BACKEND: 'codex_cli' })}
        onChange={vi.fn()}
      />,
    );

    expect(screen.getByRole('button', { name: '本地 Codex CLI' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByLabelText('API Key')).not.toBeInTheDocument();
    expect(screen.getByText('使用本机 Codex 登录态')).toBeInTheDocument();
  });

  it('switches from Codex CLI to the DeepSeek API route', () => {
    const onChange = vi.fn();
    render(
      <AIConnectionModePanel
        items={configItems({ GENERATION_BACKEND: 'codex_cli' })}
        onChange={onChange}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'API Key' }));

    expect(changedValues(onChange)).toEqual(new Map([
      ['GENERATION_BACKEND', 'litellm'],
      ['GENERATION_FALLBACK_BACKEND', 'litellm'],
      ['AGENT_GENERATION_BACKEND', 'litellm'],
      ['LLM_CHANNELS', ''],
      ['LITELLM_CONFIG', ''],
      ['LITELLM_FALLBACK_MODELS', ''],
      ['LITELLM_MODEL', 'deepseek/deepseek-v4-flash'],
      ['AGENT_LITELLM_MODEL', 'deepseek/deepseek-v4-flash'],
    ]));
  });

  it('selects ChatGPT and synchronizes regular and Agent model routes', () => {
    const onChange = vi.fn();
    render(
      <AIConnectionModePanel
        items={configItems({
          GENERATION_BACKEND: 'litellm',
          LITELLM_MODEL: 'deepseek/deepseek-v4-flash',
        })}
        onChange={onChange}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /ChatGPT/ }));

    const changes = changedValues(onChange);
    expect(changes.get('GENERATION_BACKEND')).toBe('litellm');
    expect(changes.get('AGENT_GENERATION_BACKEND')).toBe('litellm');
    expect(changes.get('LITELLM_MODEL')).toBe('openai/gpt-5.5');
    expect(changes.get('AGENT_LITELLM_MODEL')).toBe('openai/gpt-5.5');
    expect(changes.get('OPENAI_MODEL')).toBe('gpt-5.5');
    expect(changes.get('OPENAI_BASE_URL')).toBe('https://api.openai.com/v1');
  });

  it('replaces a provider key in single-key mode and clears multi-key precedence', () => {
    const onChange = vi.fn();
    render(
      <AIConnectionModePanel
        items={configItems({
          GENERATION_BACKEND: 'litellm',
          LITELLM_MODEL: 'openai/gpt-5.5',
          OPENAI_API_KEY: '******',
        })}
        onChange={onChange}
      />,
    );

    fireEvent.change(screen.getByLabelText('API Key'), { target: { value: 'sk-new-key' } });

    expect(onChange).toHaveBeenCalledWith('OPENAI_API_KEY', 'sk-new-key');
    expect(onChange).toHaveBeenCalledWith('OPENAI_API_KEYS', '');
  });

  it('updates the selected provider model for both execution paths', () => {
    const onChange = vi.fn();
    render(
      <AIConnectionModePanel
        items={configItems({
          GENERATION_BACKEND: 'litellm',
          LITELLM_MODEL: 'openai/gpt-5.5',
          OPENAI_MODEL: 'gpt-5.5',
        })}
        onChange={onChange}
      />,
    );

    fireEvent.change(screen.getByLabelText('模型'), { target: { value: 'gpt-custom' } });

    expect(onChange).toHaveBeenCalledWith('LITELLM_MODEL', 'openai/gpt-custom');
    expect(onChange).toHaveBeenCalledWith('AGENT_LITELLM_MODEL', 'openai/gpt-custom');
    expect(onChange).toHaveBeenCalledWith('OPENAI_MODEL', 'gpt-custom');
  });
});
