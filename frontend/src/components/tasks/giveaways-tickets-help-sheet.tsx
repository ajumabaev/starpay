"use client";

import {
  ShoppingCart,
  Shuffle,
  Ticket,
  Trophy,
  type Icon,
} from "@phosphor-icons/react";

import { useAuth } from "@/components/auth-provider";
import { ActionSheet } from "@/components/ui/action-sheet";
import { appCurrencyFromString } from "@/lib/currency-labels";
import { formatUzsAsDisplay } from "@/lib/fx-display";

const DEFAULT_THRESHOLD_UZS = "5000.00";

const ICON_BOX =
  "inline-flex size-11 shrink-0 items-center justify-center rounded-full bg-[color-mix(in_srgb,var(--primary)_18%,transparent)] text-primary";

function StepRow({
  IconComp,
  text,
}: {
  IconComp: Icon;
  text: string;
}) {
  return (
    <div className="flex items-start gap-3">
      <span className={ICON_BOX} aria-hidden>
        <IconComp size={20} weight="fill" />
      </span>
      <p className="min-w-0 flex-1 pt-2.5 text-[13px] leading-relaxed text-foreground/85">
        {text}
      </p>
    </div>
  );
}

type Props = {
  open: boolean;
  onClose: () => void;
  t: Record<string, string>;
};

export function GiveawaysTicketsHelpSheet({ open, onClose, t }: Props) {
  const { locale, user, publicConfig } = useAuth();
  const currencyId = appCurrencyFromString(user?.preferred_currency || "UZS");
  const thresholdUzs =
    publicConfig?.giveaway_ticket_spend_uzs?.trim() || DEFAULT_THRESHOLD_UZS;
  const amountLabel = formatUzsAsDisplay(
    thresholdUzs,
    currencyId,
    publicConfig,
    locale,
  );
  const spendStep = (t.giveawaysTicketsHelpStepTasks || "").replaceAll(
    "{amount}",
    amountLabel,
  );

  const steps: { key: string; IconComp: Icon; text: string }[] = [
    { key: "spend", IconComp: ShoppingCart, text: spendStep },
    { key: "entry", IconComp: Ticket, text: t.giveawaysTicketsHelpStepEntry },
    { key: "chance", IconComp: Trophy, text: t.giveawaysTicketsHelpStepChance },
    { key: "random", IconComp: Shuffle, text: t.giveawaysTicketsHelpStepRandom },
  ];

  return (
    <ActionSheet
      open={open}
      onClose={onClose}
      title={t.giveawaysTicketsHelpTitle}
      headerless
      maxHeight="78%"
    >
      <div className="flex min-h-0 flex-col gap-5 pb-2 pt-1">
        <div className="flex flex-col items-center gap-4 px-1 pt-2">
          <span
            className="inline-flex size-16 items-center justify-center rounded-full bg-primary text-primary-foreground"
            aria-hidden
          >
            <Ticket size={32} weight="fill" />
          </span>
          <h2 className="text-center text-xl font-semibold tracking-tight text-foreground">
            {t.giveawaysTicketsHelpTitle}
          </h2>
        </div>

        <div className="flex flex-col gap-4 pr-0.5">
          {steps.map((step) => (
            <StepRow key={step.key} IconComp={step.IconComp} text={step.text} />
          ))}
        </div>
      </div>
    </ActionSheet>
  );
}
