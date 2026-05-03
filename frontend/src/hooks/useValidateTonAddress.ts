import { useState, useRef, useCallback, useEffect } from 'react';
import apiClient from '@/lib/apiClient';

const DEBOUNCE_MS = 500;

export type ValidationStatus = 'idle' | 'loading' | 'valid' | 'not_found' | 'error';

export interface TonValidationResult {
    validatedAddress: string | null;
    status: ValidationStatus;
    validate: (input: string) => void;
    reset: () => void;
}

const VALIDATE_CACHE: Record<string, { data: any; timestamp: number }> = {};
const CACHE_TTL = 60 * 1000;

export function useValidateTonAddress(): TonValidationResult {
    const [validatedAddress, setValidatedAddress] = useState<string | null>(null);
    const [status, setStatus] = useState<ValidationStatus>('idle');
    const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
    const currentInputRef = useRef<string>('');

    const validate = useCallback((input: string) => {
        const address = input.trim();
        currentInputRef.current = address;

        if (!address) {
            if (timerRef.current) clearTimeout(timerRef.current);
            setStatus('idle');
            setValidatedAddress(null);
            return;
        }

        // Frontend validation: 
        // 1. Wallet addresses: 48 characters, base64url, starts with E, U, k, 0
        // 2. Fragment Usernames: Starts with @ (4-32 chars) OR is a long alpha-numeric string
        const isWalletAddress = /^[EUk0][a-zA-Z0-9_-]{47}$/.test(address);
        const isUsername = /^@[a-zA-Z0-9_]{4,32}$/.test(address);

        if (!isWalletAddress && !isUsername) {
            if (timerRef.current) clearTimeout(timerRef.current);
            setStatus('not_found');
            setValidatedAddress(null);
            return;
        }

        const cacheEntry = VALIDATE_CACHE[address];
        const now = Date.now();
        if (cacheEntry && now - cacheEntry.timestamp < CACHE_TTL) {
            const data = cacheEntry.data;
            if (data.valid) {
                setValidatedAddress(data.name || address);
                setStatus('valid');
            } else {
                setValidatedAddress(null);
                setStatus('not_found');
            }
            return;
        }

        setStatus('loading');

        if (timerRef.current) clearTimeout(timerRef.current);
        timerRef.current = setTimeout(async () => {
            try {
                const res = await apiClient.post('/api/v1/fragment/validate-ton/', { username: address });
                const data = res.data;

                VALIDATE_CACHE[address] = { data, timestamp: Date.now() };

                if (currentInputRef.current !== address) return;

                if (data.valid) {
                    setValidatedAddress(data.name || address);
                    setStatus('valid');
                } else {
                    setValidatedAddress(null);
                    setStatus('not_found');
                }
            } catch {
                if (currentInputRef.current !== address) return;
                setStatus('idle');
                setValidatedAddress(null);
            }
        }, DEBOUNCE_MS);
    }, []);

    const reset = useCallback(() => {
        if (timerRef.current) clearTimeout(timerRef.current);
        currentInputRef.current = '';
        setValidatedAddress(null);
        setStatus('idle');
    }, []);

    useEffect(() => () => {
        if (timerRef.current) clearTimeout(timerRef.current);
    }, []);

    return { validatedAddress, status, validate, reset };
}
