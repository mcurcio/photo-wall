import type { Meta, StoryObj } from "@storybook/react-vite";

import type { CentralFaultView, CentralLayerView } from "../generated/contract";
import { CentralLayer } from "./central-layer";
import { AT, WORKING } from "./hardware.fixtures";

/** Domain/CentralLayer: Central's own state on Hardware, in the words it states. */
const atFault = (...faults: CentralFaultView[]): { central: CentralLayerView } =>
  ({ central: { ...WORKING, state: "at_fault", faults } });
const away = (reason: string | null, status: "unavailable" | "unreachable" = "unavailable") =>
  ({ central: null, health: { status, reason } });
const KITCHEN_AND_HALL = [{ id: "kitchen", name: "Kitchen" }, { id: "hall", name: "Hall" }];

const meta = {
  title: "Domain/CentralLayer",
  component: CentralLayer,
  args: { central: WORKING, health: { status: "ok", reason: null }, now: AT, onRetry: () => undefined },
} satisfies Meta<typeof CentralLayer>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Working: Story = {};
export const Starting: Story = { args: { central: { ...WORKING, state: "starting" } } };
export const Loading: Story = { args: { central: null, loading: true } };

// What it cannot state itself: from /healthz, or from no answer at all.
export const NoAnswer: Story = { args: away(null, "unreachable") };
export const DatabaseAway: Story = { args: away("database unavailable") };
export const SchedulerStopped: Story = { args: away("scheduler stale") };

// Each fault it states.
export const JobFailing: Story = { args: { central: { state: "at_fault",
  faults: [{ code: "job_failing", severity: "alarm", job: "planning", since: AT - 900 }],
  jobs: WORKING.jobs.map((job) => (job.name === "planning" ? { ...job, state: "failing", since: AT - 900, reason: "OperationalError" }
    : job)) } } };
export const BackgroundStopped: Story = { args: atFault({ code: "background_stopped", severity: "alarm" }) };
export const NodesUnreachable: Story = { args: atFault({ code: "nodes_unreachable", severity: "alarm" }) };
/** A step of setting Photo Wall up, not a fault: it works. */
export const HubNotSetUp: Story = { args: { central: { ...WORKING, faults: [{ code: "hub_not_set_up", severity: null }] } } };
export const PlanningLeftOut: Story = { args: atFault({ code: "planning_left_out", severity: "notice", scene_id: "holidays" }) };
export const NoInstructions: Story = { args: atFault({ code: "no_instructions", severity: "alarm", frames: KITCHEN_AND_HALL }) };
export const Behind: Story = { args: atFault({ code: "behind", severity: "notice", frames: KITCHEN_AND_HALL.slice(0, 1) }) };
