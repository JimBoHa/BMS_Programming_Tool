import "./point-command-slots.css";

type Row = Record<string, any>;
type Slot = { state: "empty" | "value" | "unknown"; text: string };

function belongs(row: Row | undefined, object: string, index: number) {
  return (
    row?.object === object &&
    row.property === "priority-array" &&
    row.property_id === 87 &&
    row.array_index === index
  );
}

function display(value: unknown): string {
  if (Object.is(value, -0)) return "−0";
  if (
    typeof value === "object" &&
    value !== null &&
    "native_datatype" in value &&
    "value" in value &&
    typeof value.value === "number"
  )
    return String(value.value);
  return JSON.stringify(value) ?? "Unavailable";
}

function slot(row: Row | undefined): Slot {
  if (!row || row.status !== "ok")
    return {
      state: "unknown",
      text: typeof row?.status === "string" ? row.status : "Not read",
    };
  const choice = row.value;
  if (choice?.type === "null" && choice.value === null)
    return { state: "empty", text: "Null" };
  if (
    typeof choice?.type !== "string" ||
    !choice.type ||
    choice.type === "null" ||
    choice.value == null ||
    choice.value?.decode_status === "opaque"
  )
    return { state: "unknown", text: "Unresolved value" };
  return { state: "value", text: display(choice.value) + " · " + choice.type };
}

function readSlots(object: string, array: Row) {
  const elements: Row[] = Array.isArray(array.elements) ? array.elements : [];
  const valid =
    elements.length <= 16 &&
    elements.every((row, i) => belongs(row, object, i + 1));
  const slots = Array.from({ length: 16 }, (_, i) =>
    slot(valid ? elements[i] : undefined),
  );
  const count = array.count_read;
  const correctCount =
    belongs(count, object, 0) && count.status === "ok" && count.value === 16;
  const complete =
    valid &&
    correctCount &&
    array.status === "ok" &&
    array.complete === true &&
    array.read_in_progress === false &&
    slots.every((s) => s.state !== "unknown");
  return { slots, complete };
}

export function PointCommandSlots({
  point,
  verified,
}: {
  point: Row;
  verified: boolean;
}) {
  const object = point.object;
  const array = point.properties["priority-array"];
  if (!array || array.status === "not_applicable") return null;
  const { slots, complete } = readSlots(object, array);
  const active = slots.flatMap((s, i) =>
    s.state === "value" ? [{ ...s, index: i + 1 }] : [],
  );
  const fallback = point.properties["relinquish-default"];
  const trusted = verified === true && point.identity_verified === true;
  const defaultRead =
    fallback?.status === "ok" &&
    fallback.object === object &&
    fallback.property === "relinquish-default" &&
    fallback.property_id === 104 &&
    fallback.array_index === null &&
    fallback.value != null;
  return (
    <section
      className="point-command-slots"
      aria-label={"Observed command slots " + object}
    >
      <h3>Command slots · {object}</h3>
      {!trusted && (
        <p role="status">
          Identity unverified. Confirm the selected device and point before
          interpreting these observations.
        </p>
      )}
      {!complete && (
        <p role="status">
          Partial priority evidence. Missing reads may hide other commands.
          Check the raw evidence or inspect the point again.
        </p>
      )}
      {active.length > 0 ? (
        <dl aria-label="Slots with observed values">
          {active.map((s) => (
            <div key={s.index}>
              <dt>Priority {s.index}</dt>
              <dd>{s.text}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p>
          {complete
            ? "All 16 slots returned Null."
            : "No command value was confirmed in the available reads."}
        </p>
      )}
      <p>
        Relinquish default ·{" "}
        {defaultRead ? display(fallback.value) : "Unavailable"}
      </p>
      <details>
        <summary>Review all 16 slots</summary>
        <ol aria-label="Priority slots in numeric order">
          {slots.map((s, i) => (
            <li key={i}>
              <span>Priority {i + 1}</span>
              <span>{s.text}</span>
            </li>
          ))}
        </ol>
      </details>
    </section>
  );
}
