import { type ClassValue, clsx } from 'clsx';
import { twMerge } from 'tailwind-merge';

/** Merge Tailwind class names safely */
export function cn(...inputs: ClassValue[]) {
    return twMerge(clsx(inputs));
}

/**
 * Format a number in German locale (1.234.567) followed by UZS
 * Matches the original Intl.NumberFormat('de-DE') usage
 */
export function formatCurrency(value: number | string): string {
    const num = typeof value === 'string' ? parseFloat(value) : value;
    if (isNaN(num)) return '';
    return new Intl.NumberFormat('de-DE').format(num) + ' UZS';
}

/**
 * Format a number as '100 000' (if integer) or '100 000.50' (if has decimals),
 * using space as thousands separator and dot as decimal separator.
 */
export function formatNumber(value: number | string | null | undefined): string {
    if (value === null || value === undefined) return '—';
    const num = typeof value === 'string' ? parseFloat(value) : value;
    if (isNaN(num)) return '—';
    const parts = num.toFixed(2).split('.');
    const intPart = Number(parts[0]).toLocaleString('en-US').replace(/,/g, ' ');
    if (parts[1] === '00') {
        return intPart;
    } else {
        return `${intPart}.${parts[1]}`;
    }
}

/**
 * Format seconds as H:MM:SS
 * Matches the original formatTime() in the templates
 */
export function formatTime(seconds: number): string {
    if (seconds <= 0) return '0:00:00';
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    const secs = seconds % 60;
    return `${hours}:${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

/**
 * Copy text to clipboard, returns success boolean
 */
export async function copyToClipboard(text: string): Promise<boolean> {
    try {
        if (navigator.clipboard?.writeText) {
            await navigator.clipboard.writeText(text);
            return true;
        }
        // Fallback
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.left = '-9999px';
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        const ok = document.execCommand('copy');
        document.body.removeChild(ta);
        return ok;
    } catch {
        return false;
    }
}

/** Strip leading @ from a Telegram username */
export function normalizeUsername(value: string): string {
    return value.trim().replace(/^@/, '');
}
