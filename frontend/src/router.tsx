import { createBrowserRouter, Navigate } from 'react-router-dom';
import { StarsPage } from '@/pages/StarsPage';
import { OrdersPage } from '@/pages/OrdersPage';
import { PaymentPage } from '@/pages/PaymentPage';
import { SuccessPage } from '@/pages/SuccessPage';
import { ReferralPage } from '@/pages/ReferralPage';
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
        path: '/success',
        element: <SuccessPage />,
    },
    {
        path: '*',
        element: <Navigate to="/" replace />,
    },
]);