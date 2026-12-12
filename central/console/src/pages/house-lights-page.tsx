import { useCallback } from "react";

import { frameNames, frameOverview } from "../domain/fed-frame";
import { readHomeAssistant } from "../domain/home-assistant/api";
import {
  readRoomLights, removeColourSensor, removeRoomLight, removeSensor, saveColourSensor, saveRoomLight, saveSensor,
} from "../domain/room-lights/api";
import { refusalWords } from "../domain/room-lights/model";
import { RoomLights } from "../domain/room-lights/room-lights";
import { SourcesInDoubt } from "../domain/room-lights/sources-in-doubt";
import { useSourcesInDoubt } from "../domain/room-lights/use-sources-in-doubt";
import type {
  ColourSensor, ColourSensorView, HeardEntityView, RoomLight, RoomLightsView, RoomLightView, Sensor, SensorView,
} from "../generated/contract";
import { playerSerial } from "../health.js";
import { NOT_READ, nextRead, type PageRead, PolledPage } from "../patterns/polled-page";
import { useSaveNote } from "../patterns/save-dialog";
import { nodeName } from "../players.js";
import { usePolledRead } from "../polledRead.js";
import { sinceTime } from "../timeWords.js";
import { Link } from "../ui/link";

/** How often the page reads the lights again while it is shown: a light switched shows within this. */
const CADENCE_MS = 3000;

type Read = PageRead<{ view: RoomLightsView; heard: readonly HeardEntityView[] }>;

/**
 * House › Lights (`#/lights`): first the room lights Central is in doubt of, each with what to do and the
 * Frames that use it (where Find the cause leads for a Frame they black), then the house's room lights,
 * Sensors and colour sensors with their last states, read every CADENCE_MS while shown (a light switched in the house shows its new state) and again after
 * each change; a failed read keeps the last one with a line saying so. The smart home's light,
 * illuminance and colour-temperature entities (Home Assistant's states as Central last heard them) are the picker's
 * choices; without them the page still reads, with nothing to pick. Changes go straight to
 * Central, which refuses one that would break a rule (a light a Frame uses, a Sensor that measures
 * a light, a colour sensor a light follows) in words.
 */
export function HouseLightsPage({ snapshot, bootFacts }: { snapshot: object | null; bootFacts: object | null }) {
  const load = useCallback(async (previous: Read): Promise<Read> => {
    const [house, states] = await Promise.all([readRoomLights(), readHomeAssistant()]);
    return nextRead(previous, house.ok ? { view: house.view, heard: states.ok ? states.view.entities : [] } : null);
  }, []);
  const { value: read, refresh } = usePolledRead(load, { cadenceMs: CADENCE_MS, initial: NOT_READ as Read });
  const sources = useSourcesInDoubt();
  const names = frameNames(snapshot);
  const { note, settle } = useSaveNote(refresh);
  const notSaved = (answer: { error: string }) => refusalWords("Not saved", answer.error);
  const notRemoved = (answer: { error: string }) => refusalWords("Not removed", answer.error);
  return (
    <>
      <SourcesInDoubt read={sources} names={sources.names} since={(at) => sinceTime(at)}
        frameLink={(id) => <Link href={frameOverview(id)}>{names.get(id) ?? `Frame ${id}`}</Link>} />
      <PolledPage read={read} onRetry={() => void refresh()} what="Central did not answer with the house's lights."
        stale="Central did not answer the last read: these are the lights as last read.">
        {({ view, heard }) => (
          <RoomLights view={view} heard={heard} note={note} nodeName={(id) => nodeName(id, playerSerial(bootFacts as never, id))}
            since={(at) => sinceTime(at)}
            onSaveLight={(id: string, light: RoomLight) => settle(saveRoomLight(id, light), `Saved ${light.name}.`, notSaved)}
            onRemoveLight={(light: RoomLightView) => settle(removeRoomLight(light.id), `Removed ${light.light.name}.`, notRemoved)}
            onSaveSensor={(id: string, sensor: Sensor) => settle(saveSensor(id, sensor), `Saved ${sensor.name}.`, notSaved)}
            onRemoveSensor={(sensor: SensorView) => settle(removeSensor(sensor.id), `Removed ${sensor.sensor.name}.`, notRemoved)}
            onSaveColourSensor={(id: string, sensor: ColourSensor) => settle(saveColourSensor(id, sensor), `Saved ${sensor.name}.`, notSaved)}
            onRemoveColourSensor={(sensor: ColourSensorView) =>
              settle(removeColourSensor(sensor.id), `Removed ${sensor.sensor.name}.`, notRemoved)} />
        )}
      </PolledPage>
    </>
  );
}
