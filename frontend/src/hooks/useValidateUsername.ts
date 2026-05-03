import { useState, useRef, useCallback, useEffect } from 'react';
import apiClient from '@/lib/apiClient';
import { normalizeUsername } from '@/lib/utils';
import { MOCK_VALIDATE_RESULT } from '@/lib/mockData';

const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true';
const DEBOUNCE_MS = 750;

export type ValidationStatus = 'idle' | 'loading' | 'valid' | 'not_found' | 'error';

export interface UsernameValidationResult {
    validatedUsername: string | null;
    displayName: string | null;
    photoUrl: string | null;
    status: ValidationStatus;
    validate: (input: string) => void;
    reset: () => void;
}

/**
 * Username validation hook — mirrors the validateUsername() function in stars/index.html.
 * Debounces API calls by 750ms. Returns status + reset to clear validated state.
 */

// Simple in-memory cache for username validation (key: username, value: {data, timestamp})
const VALIDATE_CACHE: Record<string, { data: any; timestamp: number }> = {};
const CACHE_TTL = 60 * 1000; // 1 minute

export function useValidateUsername(): UsernameValidationResult {
    const [validatedUsername, setValidatedUsername] = useState<string | null>(null);
    const [displayName, setDisplayName] = useState<string | null>(null);
    const [photoUrl, setPhotoUrl] = useState<string | null>(null);
    const [status, setStatus] = useState<ValidationStatus>('idle');
    const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
    const currentInputRef = useRef<string>('');

    const validate = useCallback((input: string) => {
        const username = normalizeUsername(input);
        currentInputRef.current = username;

        if (!username) {
            if (timerRef.current) clearTimeout(timerRef.current);
            setStatus('idle');
            setValidatedUsername(null);
            setDisplayName(null);
            setPhotoUrl(null);
            return;
        }

        // Frontend validation
        const isValidFormat = /^[a-zA-Z0-9_]{4,32}$/.test(username);
        if (!isValidFormat) {
            if (timerRef.current) clearTimeout(timerRef.current);
            setStatus('not_found');
            setValidatedUsername(null);
            setDisplayName(null);
            setPhotoUrl(null);
            return;
        }

        // Check cache first
        const cacheEntry = VALIDATE_CACHE[username];
        const now = Date.now();
        if (cacheEntry && now - cacheEntry.timestamp < CACHE_TTL) {
            const data = cacheEntry.data;
            if (data.valid) {
                setValidatedUsername(username);
                setDisplayName(data.display_name ?? data.name ?? username);
                setPhotoUrl(data.photo_url ?? null);
                setStatus('valid');
            } else {
                const err = data.error ?? '';
                setValidatedUsername(null);
                setDisplayName(null);
                setPhotoUrl(null);
                if (err.includes('not found') || err.includes('Invalid username')) {
                    setStatus('not_found');
                } else {
                    setStatus('idle');
                }
            }
            return;
        }

        setStatus('loading');

        if (timerRef.current) clearTimeout(timerRef.current);
        timerRef.current = setTimeout(async () => {
            try {
                let data: { valid: boolean; display_name?: string; name?: string; photo_url?: string; error?: string };
                if (USE_MOCK) {
                    await new Promise((r) => setTimeout(r, 400)); // simulate latency
                    data = MOCK_VALIDATE_RESULT;
                } else {
                    const res = await apiClient.post('/api/v1/fragment/validate-username/', { username });
                    data = res.data;
                }

                // Cache the result
                VALIDATE_CACHE[username] = { data, timestamp: Date.now() };

                // Make sure the result is still for the current input
                if (currentInputRef.current !== username) return;

                if (data.valid) {
                    setValidatedUsername(username);
                    setDisplayName(data.display_name ?? data.name ?? username);
                    setPhotoUrl(data.photo_url ?? null);
                    setStatus('valid');
                } else {
                    const err = data.error ?? '';
                    setValidatedUsername(null);
                    setDisplayName(null);
                    setPhotoUrl(null);
                    if (err.includes('not found') || err.includes('Invalid username')) {
                        setStatus('not_found');
                    } else {
                        setStatus('idle'); // suppress other errors (rate limit, server, format)
                    }
                }
            } catch {
                if (currentInputRef.current !== username) return;
                setStatus('idle'); // suppress network errors
                setValidatedUsername(null);
                setDisplayName(null);
                setPhotoUrl(null);
            }
        }, DEBOUNCE_MS);
    }, []);

    const reset = useCallback(() => {
        if (timerRef.current) clearTimeout(timerRef.current);
        currentInputRef.current = '';
        setValidatedUsername(null);
        setDisplayName(null);
        setPhotoUrl(null);
        setStatus('idle');
    }, []);

    // Cleanup on unmount
    useEffect(() => () => {
        if (timerRef.current) clearTimeout(timerRef.current);
    }, []);

    return { validatedUsername, displayName, photoUrl, status, validate, reset };
}
