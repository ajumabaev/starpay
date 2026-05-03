import { useState, useRef, useLayoutEffect } from "react";
import { useNavigate } from "react-router-dom";
import { X, Search, Info } from "lucide-react";
import { TONIcon } from "@/components/ui/TONIcon";
import { useTranslation } from "react-i18next";
import { AppLayout } from "@/components/layout/AppLayout";
import { Header } from "@/components/layout/Header";
import { useCreateOrder } from "@/hooks/useOrders";
import { BottomNavbar } from "@/components/layout/BottomNavbar";
import { useTonConfig } from "@/hooks/useTonConfig";
import { formatNumber } from "@/lib/utils";
import { cn } from "@/lib/utils";
import { showToast } from "@/store/toastStore";
import { useValidateTonAddress } from "@/hooks/useValidateTonAddress";

export function ExchangePage() {
  const navigate = useNavigate();
  const { t } = useTranslation();

  const TABS = [
    { name: t("pages.stars.title"), url: "/stars" },
    { name: t("pages.exchange.title"), url: "/exchange" },
  ];

  const { data: config } = useTonConfig();

  const createOrder = useCreateOrder();

  const { validatedAddress, status, validate, reset } = useValidateTonAddress();

  const minQty = config?.min_ton ?? 1;
  const maxQty = config?.max_ton ?? 50;
  const pricePerTon = config?.price_per_ton ?? 220;

  const [inputValue, setInputValue] = useState("");
  const [quantity, setQuantity] = useState("");
  const [qtyError, setQtyError] = useState("");
  const [addressError, setAddressError] = useState("");
  const [priceDisplay, setPriceDisplay] = useState("");
  const [isMultiLine, setIsMultiLine] = useState(false);
  const qtyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const isLoading = status === "loading";
  const isLocked = status === "valid" || isLoading;

  // Update address error based on status
  // Use useLayoutEffect to avoid flicker or useEffect if useLayoutEffect is already used
  useLayoutEffect(() => {
    if (status === "not_found") {
      setAddressError(t("pages.exchange.addressError"));
    } else {
      setAddressError("");
    }
  }, [status, t]);

  // Auto-resize textarea
  useLayoutEffect(() => {
    const textarea = textareaRef.current;
    if (textarea) {
      textarea.style.height = "auto";
      const scrollHeight = textarea.scrollHeight;
      // Standard h-12 is 48px. A single line with padding is around 48-52px.
      // 2 lines will be around 68px+.
      const multiLineThreshold = 56;
      setIsMultiLine(scrollHeight > multiLineThreshold);

      // Limit to 2 lines
      const maxHeight = 128;
      textarea.style.height = Math.min(scrollHeight, maxHeight) + "px";
      textarea.style.overflowY = scrollHeight > maxHeight ? "auto" : "hidden";
    }
  }, [inputValue, validatedAddress, isLocked]);

  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    if (isLocked) return;
    const val = e.target.value;
    setInputValue(val);
    reset();
    setAddressError("");
  };

  const handleInputBlur = () => {
    if (isLocked || !inputValue.trim()) return;
    validate(inputValue);
  };

  const handleBuy = async () => {
    setAddressError("");
    setQtyError("");

    if (!inputValue.trim()) {
      setAddressError(t("pages.exchange.enterAddress"));
      return;
    }

    if (!validatedAddress || status !== "valid") {
      setAddressError(t("pages.exchange.enterAddress")); // Fallback error, user must wait
      return;
    }

    const qty = parseFloat(quantity || "0");
    if (isNaN(qty) || qty < minQty || qty > maxQty) {
      setQtyError(t("pages.stars.quantityError"));
      return;
    }

    try {
      const order = await createOrder.mutateAsync({
        recipient: validatedAddress,
        quantity: qty,
        product_type: "ton",
      });
      navigate("/success", { state: { order } });
    } catch (err: any) {
      const data = err?.response?.data;
      if (!(err?.response?.status === 409 && data?.notify)) {
        const msg = data?.error || data?.detail || t("common.error");
        showToast(msg, "error");
      }
    }
  };

  const handleClear = () => {
    if (isLoading) return;
    reset();
    setInputValue("");
    setAddressError("");
  };

  const handleQtyChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const val = e.target.value;
    setQuantity(val);
    setQtyError("");
    setPriceDisplay("");
    if (qtyTimerRef.current) clearTimeout(qtyTimerRef.current);
    if (val) {
      qtyTimerRef.current = setTimeout(() => {
        const qty = parseFloat(val) || 0;
        if (qty < minQty) {
          setQtyError(t("pages.stars.quantityError"));
        } else if (qty > maxQty) {
          setQtyError(t("pages.stars.quantityError"));
        } else {
          setPriceDisplay(formatNumber(qty * pricePerTon) + " UZS");
        }
      }, 750);
    }
  };

  const showError = status === "not_found" && addressError;
  const showSearch = !showError;

  return (
    <AppLayout
      subNav={
        <BottomNavbar
          id="buy-btn"
          onClick={handleBuy}
          disabled={createOrder.isPending}
        >
          {createOrder.isPending ? t("common.loading") : t("common.buy")}
        </BottomNavbar>
      }
    >
      <Header tabs={TABS} activeTab={t("pages.exchange.title")} />

      <main className="pb-[174px]">
        <div className="space-y-4.5 py-5">
          {/* ── Recipient ── */}
          <div className="flex flex-col gap-3">
            <h2 className="text-sm font-medium flex items-center">
              {t("pages.exchange.address")}
            </h2>
            <form
              className="flex-1"
              onSubmit={(e) => {
                e.preventDefault();
                if (!isLocked && inputValue.trim()) validate(inputValue);
              }}
            >
              <label
                className={cn(
                  "flex flex-1 cursor-text relative",
                  isLocked && "cursor-default",
                )}
              >
                {/* Search icon */}
                {showSearch && !isLoading && (
                  <Search
                    className="w-6 h-6 absolute top-3 text-on-secondary left-3 transition-opacity duration-200"
                    strokeWidth={1.5}
                  />
                )}
                {/* Error icon */}
                {showError && !isLoading && (
                  <Info
                    className="w-6 h-6 absolute top-3 text-error left-3 transition-opacity duration-200"
                    strokeWidth={1.5}
                  />
                )}
                {/* Loading spinner */}
                {isLoading && (
                  <div className="absolute top-3 left-3 w-6 h-6">
                    <div className="w-6 h-6 rounded-full border-2 border-[#FFFFFF1A] border-t-accent animate-spin" />
                  </div>
                )}

                <textarea
                  ref={textareaRef}
                  id="recipient-input"
                  name="address"
                  enterKeyHint="search"
                  placeholder={t("pages.exchange.enterAddress")}
                  value={
                    isLocked ? (validatedAddress ?? inputValue) : inputValue
                  }
                  onChange={handleInputChange}
                  onBlur={handleInputBlur}
                  readOnly={isLocked}
                  autoComplete="off"
                  autoCorrect="off"
                  spellCheck="false"
                  rows={1}
                  className={cn(
                    "w-full min-h-[48px] focus:outline-none focus:ring-1 text-[13px] placeholder-on-secondary text-on-primary py-3.5 pl-13 pr-10 bg-secondary transition-colors resize-none leading-relaxed",
                    isMultiLine ? "rounded-[18px]" : "rounded-full",
                    showError
                      ? "focus:ring-error ring-1 ring-error"
                      : "focus:ring-accent",
                    isLocked &&
                      "read-only:focus:outline-none read-only:focus:ring-0 pointer-events-none cursor-default",
                  )}
                />

                {/* Clear button */}
                {(isLocked || inputValue.length > 1) && (
                  <button
                    type="button"
                    id="recipient-clear-btn"
                    onClick={handleClear}
                    className="absolute top-3 right-3 text-on-secondary"
                    aria-label="Clear"
                  >
                    <X className="w-6 h-6" strokeWidth={1.5} />
                  </button>
                )}
              </label>
            </form>
            <span id="address-error" className="h-4 text-[13px] text-error">
              {addressError}
            </span>
          </div>

          {/* ── Quantity ── */}
          <div className="flex flex-col gap-3">
            <h2 className="text-sm font-medium">{t("pages.stars.quantity")}</h2>
            <label className="flex-1 cursor-text relative">
              <TONIcon className="absolute top-1/2 -translate-y-1/2 left-3" />
              <input
                type="number"
                id="quantity-input"
                name="quantity"
                placeholder={t("pages.stars.selectQuantity")}
                min={minQty}
                max={maxQty}
                step={0.1}
                value={quantity}
                onChange={handleQtyChange}
                className="w-full h-12 focus:outline-none focus:ring-1 focus:ring-accent text-[13px] placeholder-on-secondary text-on-primary py-3 pl-13 pr-16 bg-secondary rounded-full"
              />
              {priceDisplay && (
                <span
                  id="price-display"
                  className="absolute top-1/2 -translate-y-1/2 right-3 text-[13px] font-medium text-right text-accent"
                >
                  {priceDisplay}
                </span>
              )}
            </label>
            <span id="quantity-error" className="h-4 text-[13px] text-error">
              {qtyError}
            </span>
          </div>
        </div>
      </main>
    </AppLayout>
  );
}
