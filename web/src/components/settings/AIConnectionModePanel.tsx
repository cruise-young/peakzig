import type React from 'react';
import { Cloud, KeyRound, SquareTerminal } from 'lucide-react';
import { useMemo } from 'react';
import { useUiLanguage } from '../../contexts/UiLanguageContext';
import type { UiTextKey } from '../../i18n/uiText';
import type { SystemConfigItem } from '../../types/systemConfig';
import { cn } from '../../utils/cn';
import { Input } from '../common';

type AIConnectionMode = 'api_key' | 'codex_cli';
export type AIAPIProviderId = 'deepseek' | 'openai';

export interface AIAPIProviderDefinition {
  id: AIAPIProviderId;
  labelKey: UiTextKey;
  descriptionKey: UiTextKey;
  apiKey: string;
  multiApiKey: string;
  modelPrefix: string;
  defaultModel: string;
  modelSuggestions: readonly string[];
  baseUrlKey?: string;
  defaultBaseUrl?: string;
  providerModelKey?: string;
}

export const AI_API_PROVIDERS: readonly AIAPIProviderDefinition[] = [
  {
    id: 'deepseek',
    labelKey: 'settings.aiConnectionProviderDeepSeek',
    descriptionKey: 'settings.aiConnectionProviderDeepSeekDescription',
    apiKey: 'DEEPSEEK_API_KEY',
    multiApiKey: 'DEEPSEEK_API_KEYS',
    modelPrefix: 'deepseek',
    defaultModel: 'deepseek-v4-flash',
    modelSuggestions: ['deepseek-v4-flash', 'deepseek-v4-pro', 'deepseek-chat'],
  },
  {
    id: 'openai',
    labelKey: 'settings.aiConnectionProviderOpenAI',
    descriptionKey: 'settings.aiConnectionProviderOpenAIDescription',
    apiKey: 'OPENAI_API_KEY',
    multiApiKey: 'OPENAI_API_KEYS',
    modelPrefix: 'openai',
    defaultModel: 'gpt-5.5',
    modelSuggestions: ['gpt-5.5', 'gpt-5.4-mini'],
    baseUrlKey: 'OPENAI_BASE_URL',
    defaultBaseUrl: 'https://api.openai.com/v1',
    providerModelKey: 'OPENAI_MODEL',
  },
] as const;

interface AIConnectionModePanelProps {
  items: SystemConfigItem[];
  disabled?: boolean;
  onChange: (key: string, value: string) => void;
}

function configMapFromItems(items: SystemConfigItem[]) {
  return new Map(items.map((item) => [item.key, String(item.value ?? '')]));
}

function selectedProviderId(configMap: Map<string, string>): AIAPIProviderId {
  const model = (configMap.get('LITELLM_MODEL') || '').trim().toLowerCase();
  if (model.startsWith('openai/')) {
    return 'openai';
  }
  if (model.startsWith('deepseek/')) {
    return 'deepseek';
  }
  if ((configMap.get('OPENAI_API_KEY') || '').trim() || (configMap.get('OPENAI_API_KEYS') || '').trim()) {
    return 'openai';
  }
  return 'deepseek';
}

function selectedModel(provider: AIAPIProviderDefinition, configMap: Map<string, string>) {
  const routeModel = (configMap.get('LITELLM_MODEL') || '').trim();
  const routePrefix = `${provider.modelPrefix}/`;
  if (routeModel.toLowerCase().startsWith(routePrefix)) {
    return routeModel.slice(routePrefix.length) || provider.defaultModel;
  }
  const providerModel = provider.providerModelKey
    ? (configMap.get(provider.providerModelKey) || '').trim()
    : '';
  return providerModel || provider.defaultModel;
}

export const AIConnectionModePanel: React.FC<AIConnectionModePanelProps> = ({
  items,
  disabled = false,
  onChange,
}) => {
  const { t } = useUiLanguage();
  const configMap = useMemo(() => configMapFromItems(items), [items]);
  const mode: AIConnectionMode = (configMap.get('GENERATION_BACKEND') || '').trim().toLowerCase() === 'codex_cli'
    ? 'codex_cli'
    : 'api_key';
  const providerId = selectedProviderId(configMap);
  const provider = AI_API_PROVIDERS.find((candidate) => candidate.id === providerId) || AI_API_PROVIDERS[0];
  const model = selectedModel(provider, configMap);
  const apiKey = configMap.get(provider.apiKey) || '';
  const baseUrl = provider.baseUrlKey
    ? (configMap.get(provider.baseUrlKey) || provider.defaultBaseUrl || '')
    : '';

  const applyUpdates = (updates: Array<[string, string]>) => {
    updates.forEach(([key, value]) => onChange(key, value));
  };

  const applyProvider = (nextProvider: AIAPIProviderDefinition) => {
    const nextModel = selectedModel(nextProvider, configMap);
    const updates: Array<[string, string]> = [
      ['GENERATION_BACKEND', 'litellm'],
      ['GENERATION_FALLBACK_BACKEND', 'litellm'],
      ['AGENT_GENERATION_BACKEND', 'litellm'],
      ['LLM_CHANNELS', ''],
      ['LITELLM_CONFIG', ''],
      ['LITELLM_FALLBACK_MODELS', ''],
      ['LITELLM_MODEL', `${nextProvider.modelPrefix}/${nextModel}`],
      ['AGENT_LITELLM_MODEL', `${nextProvider.modelPrefix}/${nextModel}`],
    ];
    if (nextProvider.providerModelKey) {
      updates.push([nextProvider.providerModelKey, nextModel]);
    }
    if (nextProvider.baseUrlKey && !(configMap.get(nextProvider.baseUrlKey) || '').trim()) {
      updates.push([nextProvider.baseUrlKey, nextProvider.defaultBaseUrl || '']);
    }
    applyUpdates(updates);
  };

  const selectMode = (nextMode: AIConnectionMode) => {
    if (nextMode === 'codex_cli') {
      applyUpdates([
        ['GENERATION_BACKEND', 'codex_cli'],
        ['GENERATION_FALLBACK_BACKEND', 'codex_cli'],
        ['AGENT_GENERATION_BACKEND', 'codex_cli'],
      ]);
      return;
    }
    applyProvider(provider);
  };

  const updateModel = (nextModel: string) => {
    const normalized = nextModel.trim();
    onChange('LITELLM_MODEL', normalized ? `${provider.modelPrefix}/${normalized}` : '');
    onChange('AGENT_LITELLM_MODEL', normalized ? `${provider.modelPrefix}/${normalized}` : '');
    if (provider.providerModelKey) {
      onChange(provider.providerModelKey, normalized);
    }
  };

  return (
    <div data-testid="ai-connection-mode-panel" className="space-y-5">
      <div className="space-y-2">
        <div className="flex items-center gap-2">
          <Cloud className="h-4 w-4 text-primary" aria-hidden="true" />
          <p className="text-sm font-semibold text-foreground">{t('settings.aiConnectionMode')}</p>
        </div>
        <div
          className="grid grid-cols-2 gap-1 rounded-lg border settings-border bg-background/55 p-1"
          role="group"
          aria-label={t('settings.aiConnectionMode')}
        >
          <button
            type="button"
            aria-pressed={mode === 'api_key'}
            disabled={disabled}
            onClick={() => selectMode('api_key')}
            className={cn(
              'inline-flex h-11 min-w-0 items-center justify-center gap-2 rounded-md px-3 text-sm font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30 disabled:cursor-not-allowed disabled:opacity-60',
              mode === 'api_key'
                ? 'bg-card text-foreground shadow-soft-card'
                : 'text-muted-text hover:bg-card/65 hover:text-foreground',
            )}
          >
            <KeyRound className="h-4 w-4 shrink-0" aria-hidden="true" />
            {t('settings.aiConnectionModeApiKey')}
          </button>
          <button
            type="button"
            aria-pressed={mode === 'codex_cli'}
            disabled={disabled}
            onClick={() => selectMode('codex_cli')}
            className={cn(
              'inline-flex h-11 min-w-0 items-center justify-center gap-2 rounded-md px-3 text-sm font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30 disabled:cursor-not-allowed disabled:opacity-60',
              mode === 'codex_cli'
                ? 'bg-card text-foreground shadow-soft-card'
                : 'text-muted-text hover:bg-card/65 hover:text-foreground',
            )}
          >
            <SquareTerminal className="h-4 w-4 shrink-0" aria-hidden="true" />
            {t('settings.aiConnectionModeCodex')}
          </button>
        </div>
      </div>

      {mode === 'api_key' ? (
        <div className="space-y-4 border-t settings-border-soft pt-4">
          <div className="space-y-2">
            <p className="text-sm font-semibold text-foreground">{t('settings.aiConnectionProvider')}</p>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {AI_API_PROVIDERS.map((candidate) => {
                const selected = candidate.id === provider.id;
                return (
                  <button
                    key={candidate.id}
                    type="button"
                    aria-pressed={selected}
                    disabled={disabled}
                    onClick={() => applyProvider(candidate)}
                    className={cn(
                      'min-h-[72px] rounded-lg border px-4 py-3 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30 disabled:cursor-not-allowed disabled:opacity-60',
                      selected
                        ? 'border-primary/35 bg-primary/8 shadow-soft-card'
                        : 'settings-border bg-background/35 hover:border-primary/25 hover:bg-card/70',
                    )}
                  >
                    <span className="block text-sm font-semibold text-foreground">{t(candidate.labelKey)}</span>
                    <span className="mt-1 block text-xs leading-5 text-muted-text">{t(candidate.descriptionKey)}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 border-t settings-border-soft pt-4 md:grid-cols-2">
            <div className="md:col-span-2">
              <Input
                id={`ai-provider-key-${provider.id}`}
                type="password"
                iconType="key"
                allowTogglePassword
                autoComplete="off"
                label={t('settings.aiConnectionApiKey')}
                hint={apiKey.trim()
                  ? t('settings.aiConnectionApiKeyConfigured')
                  : t('settings.aiConnectionApiKeyRequired')}
                value={apiKey}
                disabled={disabled}
                onChange={(event) => {
                  onChange(provider.apiKey, event.target.value);
                  onChange(provider.multiApiKey, '');
                }}
              />
            </div>
            {provider.baseUrlKey ? (
              <Input
                id={`ai-provider-base-url-${provider.id}`}
                type="url"
                label={t('settings.aiConnectionBaseUrl')}
                value={baseUrl}
                disabled={disabled}
                onChange={(event) => onChange(provider.baseUrlKey || '', event.target.value)}
              />
            ) : null}
            <Input
              id={`ai-provider-model-${provider.id}`}
              list={`ai-provider-model-options-${provider.id}`}
              label={t('settings.aiConnectionModel')}
              hint={t('settings.aiConnectionModelHint')}
              value={model}
              disabled={disabled}
              onChange={(event) => updateModel(event.target.value)}
            />
            <datalist id={`ai-provider-model-options-${provider.id}`}>
              {provider.modelSuggestions.map((suggestion) => (
                <option key={suggestion} value={suggestion} />
              ))}
            </datalist>
          </div>
        </div>
      ) : (
        <div className="flex items-start gap-3 border-t settings-border-soft pt-4">
          <SquareTerminal className="mt-0.5 h-5 w-5 shrink-0 text-primary" aria-hidden="true" />
          <div>
            <p className="text-sm font-semibold text-foreground">{t('settings.aiConnectionCodexTitle')}</p>
            <p className="mt-1 text-xs leading-6 text-muted-text">{t('settings.aiConnectionCodexDescription')}</p>
          </div>
        </div>
      )}
    </div>
  );
};
