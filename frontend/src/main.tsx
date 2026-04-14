import React from 'react';
import ReactDOM from 'react-dom/client';
import './i18n/config'; // Initialize i18n

import { AuthProvider } from './providers/AuthProvider';
import { GlobalAppProvider } from './providers/GlobalAppProvider';
import { Toast } from './components/ui/Toast';
import { ConfirmModal } from './components/ui/ConfirmModal';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { RouterProvider } from 'react-router-dom';
import { router } from './router';
import { ErrorBoundary } from './components/ErrorBoundary';
import './index.css';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

function AppProviders() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <GlobalAppProvider>
          <RouterProvider router={router} />
          <Toast />
          <ConfirmModal />
        </GlobalAppProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ErrorBoundary>
      <AppProviders />
    </ErrorBoundary>
  </React.StrictMode>
);
