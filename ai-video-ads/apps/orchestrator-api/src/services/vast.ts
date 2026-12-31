// VAST 4.2 for connected TV, in the element order the IAB schema asks for.
import { FPS } from "@ads/render-worker/props.ts";

export const EVENTS = ["impression", "start", "firstQuartile", "midpoint", "thirdQuartile", "complete", "mute", "unmute", "pause", "resume", "skip", "click", "error"] as const;
export type AdEvent = (typeof EVENTS)[number];

export interface VastInput {
  campaignId: string;
  creativeId: string;
  adTitle: string;
  advertiser: string;
  seconds: number;
  mediaUrl: string;
  bytes: number;
  landingPageUrl: string;
  baseUrl: string;
}

export const xml = (s: string) => s.replace(/[<>&"']/g, (c) => `&#${c.charCodeAt(0)};`);
const cdata = (s: string) => `<![CDATA[${s.replaceAll("]]>", "]]]]><![CDATA[>")}]]>`;
export const clock = (s: number) => new Date(s * 1000).toISOString().slice(11, 19);

export function buildVast(v: VastInput): string {
  const track = (e: AdEvent) => cdata(`${v.baseUrl}/v1/track/${e}?camp=${v.campaignId}&creative=${v.creativeId}`);
  const watched = ["start", "firstQuartile", "midpoint", "thirdQuartile", "complete", "mute", "unmute", "pause", "resume"] as const;
  const kbps = Math.round((v.bytes * 8) / v.seconds / 1000);
  return `<?xml version="1.0" encoding="UTF-8"?>
<VAST version="4.2" xmlns="http://www.iab.com/VAST">
  <Ad id="${v.creativeId}">
    <InLine>
      <AdSystem version="1.0">CommerceEngine Video Ads</AdSystem>
      <Error>${track("error")}</Error>
      <Impression id="commerceengine">${track("impression")}</Impression>
      <AdServingId>${v.campaignId}.${v.creativeId}</AdServingId>
      <AdTitle>${xml(v.adTitle)}</AdTitle>
      <Advertiser>${xml(v.advertiser)}</Advertiser>
      <Creatives>
        <Creative id="${v.creativeId}" sequence="1">
          <Linear>
            <TrackingEvents>
${watched.map((e) => `              <Tracking event="${e}">${track(e)}</Tracking>`).join("\n")}
            </TrackingEvents>
            <Duration>${clock(v.seconds)}</Duration>
            <MediaFiles>
              <MediaFile delivery="progressive" type="video/mp4" codec="avc1" bitrate="${kbps}" width="1920" height="1080" scalable="true" maintainAspectRatio="true">${cdata(v.mediaUrl)}</MediaFile>
            </MediaFiles>
            <VideoClicks>
              <ClickTracking>${track("click")}</ClickTracking>
              <ClickThrough>${cdata(v.landingPageUrl)}</ClickThrough>
            </VideoClicks>
          </Linear>
          <UniversalAdId idRegistry="commerceengine">${v.creativeId}</UniversalAdId>
        </Creative>
      </Creatives>
    </InLine>
  </Ad>
</VAST>
`;
}

/** A programmatic deal for a demand-side platform to import, with an OpenRTB 2.6 video impression inside. */
export function buildDeal(c: { id: string; name: string; platform: string; dailyBudgetCents: number }, vastUrl: string) {
  const store: Record<string, string> = { ctv_roku: "Roku", ctv_firetv: "Fire TV", ctv_samsung: "Samsung Tizen" };
  return {
    simulated: true,
    dealName: c.name,
    dailyBudgetUsd: c.dailyBudgetCents / 100,
    vastTagUrl: vastUrl,
    imp: {
      id: "1",
      secure: 1,
      video: { mimes: ["video/mp4"], minduration: 30, maxduration: 30, protocols: [13], w: 1920, h: 1080, plcmt: 1, linearity: 1, startdelay: -1, playbackmethod: [1], api: [7] },
      pmp: { private_auction: 1, deals: [{ id: `ce-${c.id}`, at: 1, bidfloorcur: "USD" }] },
    },
    device: { devicetype: 3, os: store[c.platform] },
    frameRate: FPS,
  };
}
