import { callApi } from "../../apiWrite.js";
import type { ChannelAdd, ChannelChange, ChannelTested, NotificationSettings, NotificationsView } from "../../generated/contract";
import type { Answer } from "../answer";

/* Settings › Notifications on Central (central/notification_routes.py). Every write answers the whole
 * page again; none answers an address. */

const PATH = "/v1/operator/notifications";
const channelPath = (id: string) => `${PATH}/channels/${encodeURIComponent(id)}`;

export type ViewAnswer = Answer<"view", NotificationsView>;
export type TestAnswer = Answer<"test", ChannelTested>;

export const readNotifications = () => callApi("view", PATH, { method: "GET" }) as Promise<ViewAnswer>;
export const saveNotificationSettings = (body: NotificationSettings) =>
  callApi("view", `${PATH}/settings`, { method: "PUT", body }) as Promise<ViewAnswer>;
export const addChannel = (body: ChannelAdd) => callApi("view", `${PATH}/channels`, { method: "POST", body }) as Promise<ViewAnswer>;
export const changeChannel = (id: string, body: ChannelChange) =>
  callApi("view", channelPath(id), { method: "PUT", body }) as Promise<ViewAnswer>;
export const removeChannel = (id: string) => callApi("view", channelPath(id), { method: "DELETE" }) as Promise<ViewAnswer>;
export const testChannel = (id: string) => callApi("test", `${channelPath(id)}/test`, { method: "POST" }) as Promise<TestAnswer>;
