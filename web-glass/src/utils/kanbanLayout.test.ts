import assert from "node:assert/strict";
import test from "node:test";
import { pickKanbanDropId, reorderKanbanColumns, type DropRect } from "./kanbanLayout.ts";

type Card = { id: number; status: "todo" | "doing" | "done"; title: string };

function cols(todo: number[], doing: number[] = [], done: number[] = []) {
  const make = (ids: number[], status: Card["status"]) =>
    ids.map((id) => ({ id, status, title: String(id) }));
  return {
    todo: make(todo, "todo"),
    doing: make(doing, "doing"),
    done: make(done, "done"),
  };
}

function ids(list: Card[]) {
  return list.map((task) => task.id);
}

test("moving the first card down onto the next one sticks", () => {
  const next = reorderKanbanColumns(cols([1, 2, 3]), 1, "todo", "todo", 2);
  assert.deepEqual(ids(next!.todo), [2, 1, 3]);
});

test("moving the last card up onto the previous one sticks", () => {
  const next = reorderKanbanColumns(cols([1, 2, 3]), 3, "todo", "todo", 2);
  assert.deepEqual(ids(next!.todo), [1, 3, 2]);
});

test("moving the last card up to the first slot sticks", () => {
  const next = reorderKanbanColumns(cols([1, 2, 3]), 3, "todo", "todo", 1);
  assert.deepEqual(ids(next!.todo), [3, 1, 2]);
});

test("dropping on the empty part of a column inserts at the top", () => {
  const next = reorderKanbanColumns(cols([1, 2, 3], [4]), 3, "todo", "doing", null);
  assert.deepEqual(ids(next!.todo), [1, 2]);
  assert.deepEqual(ids(next!.doing), [3, 4]);
  assert.equal(next!.doing[0].status, "doing");
});

test("dropping on a card in another column inserts before that card", () => {
  const next = reorderKanbanColumns(cols([1, 2], [4, 5]), 1, "todo", "doing", 5);
  assert.deepEqual(ids(next!.doing), [4, 1, 5]);
});

test("dropping a card on itself does not change order", () => {
  assert.equal(reorderKanbanColumns(cols([1, 2, 3]), 1, "todo", "todo", 1), null);
});

test("empty area below a short column targets that column, not the tall neighbor", () => {
  const rects: DropRect[] = [
    { id: "col-todo", top: 0, left: 400, right: 600, bottom: 900, height: 900 },
    { id: "col-doing", top: 0, left: 200, right: 390, bottom: 900, height: 900 },
    { id: 1, top: 40, left: 420, right: 580, bottom: 120, height: 80 },
    { id: 2, top: 130, left: 420, right: 580, bottom: 700, height: 80 },
    { id: 4, top: 40, left: 220, right: 370, bottom: 120, height: 80 },
  ];
  assert.equal(pickKanbanDropId({ x: 300, y: 500 }, 2, rects), "col-doing");
});

test("pointer on a neighboring card targets that card, including the first and last", () => {
  const rects: DropRect[] = [
    { id: "col-todo", top: 0, left: 0, right: 200, bottom: 400, height: 400 },
    { id: 1, top: 20, left: 10, right: 190, bottom: 90, height: 70 },
    { id: 2, top: 100, left: 10, right: 190, bottom: 170, height: 70 },
    { id: 3, top: 180, left: 10, right: 190, bottom: 250, height: 70 },
  ];
  assert.equal(pickKanbanDropId({ x: 40, y: 130 }, 1, rects), 2);
  assert.equal(pickKanbanDropId({ x: 40, y: 50 }, 3, rects), 1);
  assert.equal(pickKanbanDropId({ x: 40, y: 210 }, 2, rects), 3);
});
