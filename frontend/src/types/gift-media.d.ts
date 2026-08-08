declare module "lottie-web/build/player/lottie_light" {
  const lottie: {
    loadAnimation: (params: {
      container: Element;
      renderer: string;
      loop: boolean;
      autoplay: boolean;
      animationData: object;
    }) => {
      destroy: () => void;
      addEventListener?: (eventName: string, callback: () => void) => void;
      removeEventListener?: (eventName: string, callback: () => void) => void;
    };
  };
  export default lottie;
}
