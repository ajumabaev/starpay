import { createBrowserRouter, Navigate } from 'react-router-dom';
import { StarsPage } from '@/pages/StarsPage';
import { OrdersPage } from '@/pages/OrdersPage';
import { PaymentPage } from '@/pages/PaymentPage';
import { SuccessPage } from '@/pages/SuccessPage';
import { ReferralPage } from '@/pages/ReferralPage';
import { ProfilePage } from '@/pages/ProfilePage';
import { ExchangePage } from '@/pages/ExchangePage';
import { SettingsLanguagePage } from '@/pages/SettingsLanguagePage';
import { FAQPage } from '@/pages/FAQPage';
// import { RankingsPage } from '@/pages/RankingsPage';

export const router = createBrowserRouter([
    {
        path: '/',
        element: <Navigate to="/stars" replace />,
    },
    {
        path: '/stars',
        element: <StarsPage />,
    },
    {
        path: '/referral',
        element: <ReferralPage />,
    },
    /* {
        path: '/rankings',
        element: <RankingsPage />,
    }, */
    {
        path: '/orders',
        element: <OrdersPage />,
    },
    {
        path: '/orders/:id/payment',
        element: <PaymentPage />,
    },
    {
        path: '/orders/active',
        element: <OrdersPage activeOnly />,
    },
    {
        path: '/orders/completed',
        element: <OrdersPage completedOnly />,
    },
    {
        path: '/orders/cancelled',
        element: <OrdersPage cancelledOnly />,
    },
    {
        path: '/success',
        element: <SuccessPage />,
    },
    {
        path: '/profile',
        element: <ProfilePage />,
    },
    {
        path: '/exchange',
        element: <ExchangePage />,
    },
    {
        path: '/settings/language',
        element: <SettingsLanguagePage />,
    },
    {
        path: '/faq',
        element: <FAQPage />,
    },
    {
        path: '*',
        element: <Navigate to="/" replace />,
    },
]);