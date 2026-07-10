import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { DisciplineRule } from '../../../api/discipline';
import { ResponsibilityChain } from '../ResponsibilityChain';

const rules: DisciplineRule[] = [
  {
    id: 'data', stage: '输入核验', owner: '数据责任', label: '数据与证据', status: 'pass',
    summary: '数据可用', blocking: false, input: '质量 medium', output: '进入研究',
  },
  {
    id: 'risk', stage: '风险预算', owner: '风险责任', label: '仓位计算', status: 'warn',
    summary: '缺少账户权益', blocking: false, reasonCode: 'account_equity_required',
  },
  {
    id: 'execution', stage: '执行闸门', owner: '执行责任', label: '回撤熔断', status: 'block',
    summary: '已触发单日停止线', blocking: true, reasonCode: 'execution_lock_triggered',
  },
];

describe('ResponsibilityChain', () => {
  it('renders owners, handoff data, and non-color status labels', () => {
    render(<ResponsibilityChain rules={rules} />);

    expect(screen.getByRole('list', { name: '交易纪律规则责任链' })).toBeInTheDocument();
    expect(screen.getByText('数据责任')).toBeInTheDocument();
    expect(screen.getByText('风险责任')).toBeInTheDocument();
    expect(screen.getByText('执行责任')).toBeInTheDocument();
    expect(screen.getByText('输入：质量 medium')).toBeInTheDocument();
    expect(screen.getByText('输出：进入研究')).toBeInTheDocument();
    expect(screen.getByText('通过')).toBeInTheDocument();
    expect(screen.getByText('待确认')).toBeInTheDocument();
    expect(screen.getByText('阻断')).toBeInTheDocument();
  });
});

