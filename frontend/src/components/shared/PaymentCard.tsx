interface PaymentCardProps {
    number: string;
    holderName: string;
}

export function PaymentCard({ number, holderName }: PaymentCardProps) {
    return (
        <div
            className="w-full rounded-3xl overflow-hidden shadow-2xl"
            style={{ background: '#1a1530', boxShadow: '0 30px 80px rgba(0,0,0,0.7)' }}
        >
            {/* Card top section */}
            <div
                className="w-full flex flex-col justify-between aspect-[374/147.71]"
                style={{
                    background: 'linear-gradient(135deg, #1a1530 0%, #2a1f50 50%, #1a1530 100%)',
                }}
            >
                <div className="flex justify-end relative z-10 px-4.5 py-6">
                    <span className="font-sans font-semibold text-white text-sm tracking-wide">
                        HUMO / UZCARD
                    </span>
                </div>
                <div className="relative z-10 px-4.5 py-6">
                    <span
                        className="font-mono font-bold text-white text-2xl tracking-widest leading-none"
                        style={{ textShadow: '0 2px 12px rgba(0,0,0,0.5)' }}
                    >
                        {number.includes('*')
                            ? number
                            : (number.replace(/\s|-/g, '').length >= 4
                                ? "•••• •••• •••• " + number.replace(/\s|-/g, '').slice(-4)
                                : "•••• •••• •••• ••••")}
                    </span>
                </div>
            </div>

            {/* Divider */}
            <div className="h-px w-full" style={{ background: 'rgba(255,255,255,0.08)' }} />

            {/* Card bottom section */}
            <div
                className="w-full flex items-center aspect-[374/88] px-4.5 py-5"
                style={{ background: 'linear-gradient(180deg, #1c1736 0%, #131025 100%)' }}
            >
                <span className="font-sans font-semibold text-white text-xl tracking-wide">
                    {holderName}
                </span>
            </div>
        </div>
    );
}
