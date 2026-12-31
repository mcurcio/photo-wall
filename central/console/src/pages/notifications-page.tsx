import { useCallback, useEffect, useMemo, useState } from "react";

import {
  addChannel, changeChannel, readNotifications, removeChannel, saveNotificationSettings, testChannel, type ViewAnswer,
} from "../domain/notifications/api";
import { NOTIFICATIONS_NOT_READ_WORDS, NOTIFICATIONS_STALE_WORDS, refusalWords } from "../domain/notifications/model";
import { type NotificationActions, Notifications } from "../domain/notifications/notifications";
import type { NotificationsView } from "../generated/contract";
import { NOT_READ, nextRead, type PageRead, PolledPage } from "../patterns/polled-page";
import { sinceTime } from "../timeWords.js";

/** Central looks once a minute. */
const POLL_MS = 30_000;

/**
 * Settings › Notifications (`#/notifications`; decision 0050): read while the page is shown. Every write
 * answers the whole page, which replaces the read at once.
 */
export function NotificationsPage() {
  const [read, setRead] = useState<PageRead<NotificationsView>>(NOT_READ);
  const load = useCallback(async () => {
    const answer = await readNotifications();
    setRead((previous) => nextRead(previous, answer.ok ? answer.view : null));
  }, []);
  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(timer);
  }, [load]);
  const actions = useMemo<NotificationActions>(() => {
    const written = async (request: Promise<ViewAnswer>) => {
      const answer = await request;
      if (!answer.ok) return refusalWords(answer.error);
      setRead((previous) => nextRead(previous, answer.view));
      return null;
    };
    return {
      save: (settings) => written(saveNotificationSettings(settings)),
      add: (channel) => written(addChannel(channel)),
      change: (id, channel) => written(changeChannel(id, channel)),
      remove: (id) => written(removeChannel(id)),
      test: async (id) => {
        const answer = await testChannel(id);
        await load();
        if (!answer.ok) return `Not sent: ${refusalWords(answer.error)}`;
        return answer.test.sent ? "Test sent. If it does not arrive, check the address." : null;     // the chip says why
      },
    };
  }, [load]);
  return (
    <PolledPage read={read} what={NOTIFICATIONS_NOT_READ_WORDS} stale={NOTIFICATIONS_STALE_WORDS} onRetry={() => void load()}>
      {(view) => <Notifications view={view} since={(at) => sinceTime(at, Date.now() / 1000)} actions={actions} />}
    </PolledPage>
  );
}
