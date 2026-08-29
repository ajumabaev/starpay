type PageCompleteListener = (page: string) => void;

const pageCompleteListeners = new Set<PageCompleteListener>();

export function subscribeOnboardingPageComplete(listener: PageCompleteListener) {
  pageCompleteListeners.add(listener);
  return () => {
    pageCompleteListeners.delete(listener);
  };
}

export function notifyOnboardingPageComplete(page: string) {
  pageCompleteListeners.forEach((l) => l(page));
}

type FlowRequestListener = (flowId: string) => void;
const flowRequestListeners = new Set<FlowRequestListener>();

export function subscribeOnboardingFlowRequest(listener: FlowRequestListener) {
  flowRequestListeners.add(listener);
  return () => {
    flowRequestListeners.delete(listener);
  };
}

/** Ask the provider to start a deferred flow (e.g. channel sheet tour). */
export function requestOnboardingFlow(flowId: string) {
  flowRequestListeners.forEach((l) => l(flowId));
}

type FlowCancelListener = (flowId: string | null) => void;
const flowCancelListeners = new Set<FlowCancelListener>();

export function subscribeOnboardingFlowCancel(listener: FlowCancelListener) {
  flowCancelListeners.add(listener);
  return () => {
    flowCancelListeners.delete(listener);
  };
}

/** Dismiss a deferred flow when its sheet closes (does not mark steps seen). */
export function cancelOnboardingFlow(flowId?: string) {
  flowCancelListeners.forEach((l) => l(flowId ?? null));
}
