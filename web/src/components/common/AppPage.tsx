import type React from 'react';
import { cn } from '../../utils/cn';

interface AppPageProps {
  children: React.ReactNode;
  className?: string;
}

export const AppPage: React.FC<AppPageProps> = ({ children, className = '' }) => {
  return (
    <main className={cn('plutus-app-page mx-auto min-h-full w-full max-w-none px-4 pb-8 pt-20 md:px-6 lg:px-8 lg:pt-8', className)}>
      {children}
    </main>
  );
};
