export const buildRiskImageFilename = (recordId: string | null | undefined, stockCode: string) =>
  `${recordId || `${stockCode}-report`}.png`;
