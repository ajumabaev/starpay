/**
 * Mock data for local development without a running Django backend.
 * Enable by setting VITE_USE_MOCK=true in .env.local
 */

export const MOCK_PACKAGES = [
    { id: 1, amount: 50, price: 11000 },
    { id: 2, amount: 100, price: 22000 },
    { id: 3, amount: 250, price: 55000 },
    { id: 4, amount: 500, price: 110000 },
    { id: 5, amount: 1000, price: 220000 },
    { id: 6, amount: 2500, price: 550000 },
    { id: 7, amount: 3000, price: 660000 },
];

export const MOCK_ORDERS = [
    {
        id: 1001,
        status: 'pending',
        created_at: new Date(Date.now() - 10 * 60 * 1000).toISOString(),
        line: { recipient: 'test_user', quantity: 100, price: 22000 },
        payment_amount: 22000,
        payment_card_number: '•••• •••• •••• 7890',
        payment_card_holder: 'JOHN DOE',
    },
    {
        id: 1002,
        status: 'completed',
        created_at: new Date(Date.now() - 2 * 3600 * 1000).toISOString(),
        line: { recipient: 'another_user', quantity: 250, price: 55000 },
        payment_amount: 55000,
    },
    {
        id: 1003,
        status: 'cancelled',
        created_at: new Date(Date.now() - 24 * 3600 * 1000).toISOString(),
        line: { recipient: 'some_user', quantity: 50, price: 11000 },
        payment_amount: 11000,
    },
];

export const MOCK_VALIDATE_RESULT = {
    valid: true,
    display_name: 'Test User',
    photo_url: undefined,
};

export const MOCK_ORDER_CREATED = {
    id: 9999,
    status: 'pending',
    created_at: new Date().toISOString(),
    line: { recipient: 'test_user', quantity: 100, price: 22000 },
    payment_amount: 22000,
    payment_card_number: '•••• •••• •••• 1234',
    payment_card_holder: 'JOHN DOE',
};

export const MOCK_STARS_CONFIG = {
    min_stars: 50,
    max_stars: 3000,
    price_per_star: 220,
};
