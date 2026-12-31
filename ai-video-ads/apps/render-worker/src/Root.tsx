import { Composition, registerRoot } from "remotion";
import { Ad } from "./Ad.tsx";
import type { AdProps } from "./props.ts";

const same = { component: Ad, durationInFrames: 900, fps: 30, defaultProps: {} as AdProps };
registerRoot(() => (
  <>
    <Composition id="SupplementAdVertical" width={1080} height={1920} {...same} />
    <Composition id="SupplementAdCTV" width={1920} height={1080} {...same} />
  </>
));
