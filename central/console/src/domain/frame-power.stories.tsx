import type { Meta, StoryObj } from "@storybook/react-vite";

import { Section } from "../ui/section";
import { DEFAULT_SETTINGS, type FramePowerView, PowerPanel } from "./frame-power";

const TEST = { request_id: "5b7f0c1e-2d4a-4f6b-9c8e-1a2b3c4d5e6f", power: "off" as const, for_seconds: 300,
  ends_at: 1_791_000_300 };

const IDLE: FramePowerView = {
  frame_id: "lobby",
  status: "idle",
  device_id: "device-a",
  output_id: "HDMI-A-1",
  display_id: "8b9e4f2d-1c3a-4b5e-8f7d-2a6c9e0b1d34",
  ...DEFAULT_SETTINGS,
  answers: ["ddc-ci", "signal-off"],
  method_in_use: "ddc-ci",
  external: { reads: null, waiting: null },
  test: null,
  result: null,
  in_force: { kind: "timetable", power: "on", request_id: null, remaining_seconds: null, since: null },
  linked: true,
  last_heard_at: 1_791_000_000,
};

const OFF_IN_FORCE = { kind: "test" as const, request_id: TEST.request_id, power: "off" as const,
  remaining_seconds: 287, since: null };

const EXTERNAL = { ...DEFAULT_SETTINGS, power_method: "external-controller" as const, power_switch: "switch.hall_tv" };
const SWITCHED: FramePowerView = { ...IDLE, ...EXTERNAL, method_in_use: "external-controller",
  external: { reads: "on", waiting: null } };
const HEARD = [
  { kind: "light" as const, entity: "light.lamp", name: "Lamp", reports: null, heard_at: 1_791_000_000 },
  { kind: "light" as const, entity: "switch.hall_tv", name: "Hall TV", reports: null, heard_at: 1_791_000_000 },
  { kind: "light" as const, entity: "switch.fan", name: "Fan", reports: null, heard_at: 1_791_000_000 },
];

const meta = {
  title: "Domain/FramePower",
  component: PowerPanel,
  args: {
    view: IDLE,
    settings: DEFAULT_SETTINGS,
    saving: null,
    heard: null,
    sent: null,
    turnedOn: false,
    sending: false,
    hardwareHref: "#/wall/frames/lobby/hardware",
    onTest: () => {},
    onSettings: () => {},
  },
  render: (args) => (
    <Section title="Power">
      <PowerPanel view={args.view} settings={args.settings} saving={args.saving} heard={args.heard} sent={args.sent} turnedOn={args.turnedOn}
        sending={args.sending} hardwareHref={args.hardwareHref} onTest={args.onTest} onSettings={args.onSettings} />
    </Section>
  ),
} satisfies Meta<typeof PowerPanel>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Best detected, the Node using DDC/CI, displays on: no test. */
export const Idle: Story = {};
/** A test sent, the Node not answering its change yet. */
export const Waiting: Story = { args: { view: { ...IDLE, status: "waiting", test: TEST } } };
/** The Node's report answers the change: the display read back off. */
export const ConfirmedOff: Story = {
  args: { view: { ...IDLE, status: "answered", test: TEST, result: "confirmed", in_force: OFF_IN_FORCE } },
};
/** The method's channel gave no answer. */
export const DidNotAnswer: Story = {
  args: { view: { ...IDLE, status: "answered", test: TEST, result: "did-not-answer", in_force: OFF_IN_FORCE } },
};
/** No method answered the Node's check: a switch in Home Assistant may. */
export const NotSupported: Story = {
  args: { view: { ...IDLE, status: "answered", test: TEST, result: "not-supported", answers: [],
    method_in_use: null } },
};
/** Turn on through signal off: the test ended, the request underneath is in force and the Node
 * restarted its picture; nothing is claimed about the display. */
export const SignalBackOn: Story = {
  args: { turnedOn: true, view: { ...IDLE, result: "signal-stopped", method_in_use: "signal-off" } },
};
/** A method chosen by hand, saved. */
export const MethodSaved: Story = {
  args: { settings: { ...DEFAULT_SETTINGS, power_method: "signal-off" },
    saving: { label: "Power method", state: "saved" } },
};
/** Bound, but the Node has not reported a display on the port yet. */
export const NoDisplayYet: Story = {
  args: { view: { ...IDLE, display_id: null, answers: [], method_in_use: null, in_force: null, last_heard_at: null } },
};
/** No Node and HDMI port feeds this Frame. */
export const Unbound: Story = {
  args: { view: { ...IDLE, status: "unbound", device_id: null, output_id: null, display_id: null, in_force: null } },
};
/** A Home Assistant switch turned the display off: the switch's word, never the display's. */
export const ExternalConfirmedOff: Story = {
  args: { settings: EXTERNAL, heard: HEARD, view: { ...SWITCHED, status: "answered", test: TEST, result: "confirmed",
    in_force: OFF_IN_FORCE, external: { reads: "off", waiting: null } } },
};
/** The switch did not do as it was asked. */
export const ExternalDidNotFollow: Story = {
  args: { settings: EXTERNAL, heard: HEARD, view: { ...SWITCHED, status: "answered", test: TEST,
    result: "did-not-answer", in_force: OFF_IN_FORCE } },
};
/** Chosen, with no switch yet. */
export const ExternalNoSwitchChosen: Story = {
  args: { settings: { ...EXTERNAL, power_switch: null }, heard: HEARD,
    view: { ...SWITCHED, power_switch: null, external: { reads: null, waiting: "no-switch-chosen" } } },
};
/** Home Assistant has reported no switch to choose. */
export const ExternalNoSwitches: Story = {
  args: { settings: { ...EXTERNAL, power_switch: null }, heard: [],
    view: { ...SWITCHED, power_switch: null, external: { reads: null, waiting: null } } },
};
/** The switch is unavailable in Home Assistant: the test waits for it. */
export const ExternalUnavailable: Story = {
  args: { settings: EXTERNAL, heard: HEARD, view: { ...SWITCHED, status: "waiting", test: TEST,
    external: { reads: null, waiting: "switch-offline" } } },
};
/** Someone turned the switch off in Home Assistant while the display should be on. */
export const ExternalChangedSince: Story = {
  args: { settings: EXTERNAL, heard: HEARD, view: { ...SWITCHED, result: "confirmed",
    external: { reads: "off", waiting: null } } },
};
/** Chosen, then the display moved to a Node whose release has no external controller. */
export const ExternalNotOnNode: Story = {
  args: { settings: EXTERNAL, heard: HEARD, view: { ...SWITCHED, method_in_use: null, external: null } },
};
