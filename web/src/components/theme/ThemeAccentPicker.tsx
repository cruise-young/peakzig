import type React from 'react';
import { useEffect, useRef, useState } from 'react';
import { Check, Palette, RotateCcw } from 'lucide-react';
import {
  getStoredThemeAccentColor,
  normalizeHexColor,
  persistThemeAccentColor,
  resetThemeAccentColor,
} from '../../utils/themeAccent';
import { cn } from '../../utils/cn';

const ACCENT_PRESETS = ['#5b35f5', '#e03481', '#14b8a6', '#2563eb', '#f97316'];

type ThemeAccentPickerProps = {
  className?: string;
};

export const ThemeAccentPicker: React.FC<ThemeAccentPickerProps> = ({ className }) => {
  const [open, setOpen] = useState(false);
  const [color, setColor] = useState(getStoredThemeAccentColor);
  const [draftColor, setDraftColor] = useState(getStoredThemeAccentColor);
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) {
      return undefined;
    }

    const handlePointerDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };

    document.addEventListener('mousedown', handlePointerDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
    };
  }, [open]);

  const applyColor = (value: string) => {
    const nextColor = persistThemeAccentColor(value);
    setColor(nextColor);
    setDraftColor(nextColor);
  };

  const applyDraftColor = () => {
    const normalizedColor = normalizeHexColor(draftColor);
    if (!normalizedColor) {
      setDraftColor(color);
      return;
    }
    applyColor(normalizedColor);
  };

  const resetColor = () => {
    const nextColor = resetThemeAccentColor();
    setColor(nextColor);
    setDraftColor(nextColor);
  };

  return (
    <div className={cn('plutus-accent-picker relative', className)} ref={containerRef}>
      <button
        type="button"
        className="plutus-topbar-icon plutus-accent-trigger"
        aria-label="配置主题色"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <span className="plutus-accent-swatch" style={{ backgroundColor: color }} />
        <Palette className="h-4 w-4" />
      </button>

      {open ? (
        <div className="plutus-accent-popover" role="dialog" aria-label="主题色配置">
          <div className="flex items-center justify-between gap-3">
            <div>
              <p className="text-sm font-semibold text-foreground">主题色</p>
              <p className="mt-0.5 text-xs text-secondary-text">实时应用到当前页面</p>
            </div>
            <input
              aria-label="选择主题色"
              className="plutus-accent-color-input"
              type="color"
              value={color}
              onChange={(event) => applyColor(event.target.value)}
            />
          </div>

          <label className="mt-4 block text-xs font-medium text-secondary-text">
            Hex
            <input
              className="plutus-accent-hex-input mt-1"
              value={draftColor}
              onBlur={applyDraftColor}
              onChange={(event) => setDraftColor(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  applyDraftColor();
                }
              }}
            />
          </label>

          <div className="mt-4 flex flex-wrap gap-2">
            {ACCENT_PRESETS.map((preset) => {
              const active = preset === color;
              return (
                <button
                  key={preset}
                  type="button"
                  className="plutus-accent-preset"
                  style={{ backgroundColor: preset }}
                  aria-label={`使用主题色 ${preset}`}
                  onClick={() => applyColor(preset)}
                >
                  {active ? <Check className="h-3.5 w-3.5" /> : null}
                </button>
              );
            })}
          </div>

          <button type="button" className="plutus-accent-reset" onClick={resetColor}>
            <RotateCcw className="h-3.5 w-3.5" />
            恢复默认
          </button>
        </div>
      ) : null}
    </div>
  );
};

export default ThemeAccentPicker;
