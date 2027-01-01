import {
  type CameraHelper,
  Box3,
  Mesh,
  type MeshBasicMaterial,
  type Object3D,
  PerspectiveCamera,
  Raycaster,
  type Scene,
  Texture,
  TextureLoader,
  Vector2,
  Vector3,
} from "three";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PLACED, STAGE } from "@/test/stage";

import type { Point } from "./api";
import { openRoom, startView, type Viewpoint } from "./stage-room";
import { aim, type StageRenderer } from "./stage-scene";

const { parts, views } = STAGE;
const [WIDTH, HEIGHT] = [400, 300];

/** A camera at a viewpoint, as the room's is. */
function lookingFrom({ eye, middle }: Viewpoint, aspect: number): PerspectiveCamera {
  const camera = new PerspectiveCamera(40, aspect, 0.05, 1000);
  camera.up.set(0, 0, 1);
  camera.position.set(...eye);
  camera.lookAt(new Vector3(...middle));
  camera.updateMatrixWorld();
  return camera;
}

describe("startView", () => {
  const rooms: Point[] = [[4, 6, 3], [30, 40, 8], [12, 3, 2.4]];
  it.each(rooms.flatMap((room) => [4 / 3, 9 / 16].map((aspect) => ({ room, aspect }))))(
    "has the whole of a room of $room m in a picture $aspect times as wide as high, from the entrance's side",
    ({ room, aspect }) => {
      const view = startView(room, aspect);
      const camera = lookingFrom(view, aspect);
      const farthest = [0, 1, 2, 3, 4, 5, 6, 7].map((corner) => {
        const at = new Vector3(corner & 1, (corner >> 1) & 1, corner >> 2).multiply(new Vector3(...room)).project(camera);
        return Math.max(Math.abs(at.x), Math.abs(at.y));
      });
      // Nothing outside it, and no smaller than it has to be.
      expect(Math.max(...farthest)).toBeLessThan(1);
      expect(Math.max(...farthest)).toBeGreaterThan(0.9);
      expect(view.eye[1]).toBeLessThan(0);
      expect(view.eye[2]).toBeGreaterThan(room[2]);
      // Left and right are where the plan has them.
      const [left, right] = [0, room[0]].map((x) => new Vector3(x, room[1] / 2, 0).project(camera).x);
      expect(left).toBeLessThan(right);
    },
  );
});

describe("openRoom", () => {
  let frames: Map<number, () => void>;
  let loaded: (() => void)[];
  const nextFrame = () => {
    const due = [...frames.values()];
    frames.clear();
    for (const draw of due) draw();
  };

  beforeEach(() => {
    frames = new Map();
    loaded = [];
    let asked = 0;
    vi.stubGlobal("requestAnimationFrame", (draw: () => void) => {
      frames.set(++asked, draw);
      return asked;
    });
    vi.stubGlobal("cancelAnimationFrame", (frame: number) => frames.delete(frame));
    vi.stubGlobal("window", { devicePixelRatio: 1 });
    vi.spyOn(TextureLoader.prototype, "load").mockImplementation((_, whenLoaded) => {
      const texture = new Texture<HTMLImageElement>();
      loaded.push(() => whenLoaded?.(texture));
      return texture;
    });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  /** The shared scene's room, opened on a stand-in for a canvas in a page. */
  function opened(at: Viewpoint | null = null, hears: Pick<Parameters<typeof openRoom>[3], "pressed"> = {}) {
    const page = Object.assign(new EventTarget(), { activeElement: null as unknown });
    const canvas = Object.assign(new EventTarget(), {
      ownerDocument: page,
      style: { touchAction: "" },
      clientWidth: WIDTH,
      clientHeight: HEIGHT,
      // Away from the window's corner, as in a page.
      getBoundingClientRect: () => ({ left: 30, top: 50 }),
      setPointerCapture: vi.fn(),
      releasePointerCapture: vi.fn(),
    });
    const heard = [listening(page), listening(canvas)];
    const renderer = {
      setPixelRatio: vi.fn(),
      setSize: vi.fn(),
      render: vi.fn<StageRenderer["render"]>(),
      forceContextLoss: vi.fn(),
      dispose: vi.fn(),
    };
    const place = { current: at };
    const told = { lost: vi.fn(), colour: "rgb(245, 181, 68)", place, ...hears };
    const room = openRoom(canvas as unknown as HTMLCanvasElement, parts, () => "", told, () => renderer)!;
    room.show(parts.shots.shot_01, PLACED);
    room.resize(WIDTH, HEIGHT);
    const [scene, camera] = renderer.render.mock.lastCall! as unknown as [Scene, PerspectiveCamera];

    /** Something the browser tells the canvas, or the page, of. Whether it's left to the page. */
    const tell = (to: EventTarget, type: string, about: object) => {
      const event = Object.assign(new Event(type, { cancelable: true }), about);
      return to.dispatchEvent(event);
    };
    return {
      room, canvas, page, renderer, place, scene, camera,
      /** What the canvas and the page are listened to for. */
      heard: () => heard.flatMap((each) => each()),
      /** Where the eye is now, and where it is around the middle of what's seen: how far, and how high, in degrees. */
      eye: () => camera.position.toArray(),
      around: () => {
        const from = camera.position.clone().sub(new Vector3(...(place.current?.middle ?? middleOf(parts.room.size))));
        return { far: from.length(), high: (Math.asin(from.z / from.length()) * 180) / Math.PI };
      },
      drag: (moves: [number, number][], button = 0) => {
        const mouse = { pointerId: 1, pointerType: "mouse", button, isPrimary: true };
        let [clientX, clientY] = [200, 150];
        tell(canvas, "pointerdown", { ...mouse, clientX, clientY });
        for (const [x, y] of moves) {
          [clientX, clientY] = [clientX + x, clientY + y];
          tell(page, "pointermove", { ...mouse, clientX, clientY });
        }
        tell(page, "pointerup", { ...mouse, clientX, clientY });
      },
      /** A finger that moves up a little, and is lifted, or is taken by the browser. */
      finger: (ends: "pointerup" | "pointercancel") => {
        const touch = { pointerId: 2, pointerType: "touch", button: 0, pageX: 200 };
        tell(canvas, "pointerdown", { ...touch, pageY: 150 });
        tell(page, "pointermove", { ...touch, pageY: 130 });
        tell(ends === "pointerup" ? page : canvas, ends, touch);
      },
      /** The mouse goes off the room. */
      leave: () => tell(canvas, "pointerleave", { pointerId: 1, pointerType: "mouse" }),
      wheel: (deltaY: number, about: object = {}) =>
        tell(canvas, "wheel", { deltaY, deltaMode: 0, ctrlKey: false, ...about }),
      key: (key: string, about: object = {}) =>
        tell(canvas, "keydown", { key, ctrlKey: false, altKey: false, metaKey: false, ...about }),
    };
  }
  /** How many listeners something has that are still to be taken away again. */
  function listening(to: EventTarget) {
    const heard = new Set<string>();
    const ids = new Map<unknown, number>();
    const key = ([type, listener, options]: Parameters<EventTarget["addEventListener"]>) => {
      ids.set(listener, ids.get(listener) ?? ids.size);
      return `${type} ${ids.get(listener)} ${typeof options === "object" ? !!options.capture : !!options}`;
    };
    const [add, remove] = [to.addEventListener.bind(to), to.removeEventListener.bind(to)];
    to.addEventListener = (...args: Parameters<typeof add>) => (heard.add(key(args)), add(...args));
    to.removeEventListener = (...args: Parameters<typeof remove>) => (heard.delete(key(args)), remove(...args));
    return () => [...heard];
  }
  const middleOf = (size: Point) => size.map((each) => each / 2) as Point;

  it("shows everyone and everything in it from where it opens, with no wall in the way", () => {
    const { scene, camera } = opened();
    scene.updateMatrixWorld(true);
    camera.updateMatrixWorld();
    const drawn: Object3D[] = [];
    scene.traverseVisible((each) => {
      if (each instanceof Mesh) drawn.push(each);
    });
    const things = parts.parts.filter((part) => part.kind !== "picture");
    const wanted = [...parts.shots.shot_01, ...things].map(({ name }) => name);
    expect(wanted.length).toBeGreaterThan(6);
    for (const name of wanted) {
      const middle = new Box3().setFromObject(scene.getObjectByName(name)!).getCenter(new Vector3()).project(camera);
      const raycaster = new Raycaster();
      raycaster.setFromCamera(new Vector2(middle.x, middle.y), camera);
      const [{ object }] = raycaster.intersectObjects(drawn, false);
      // The limbs of a figure have no name of their own.
      expect(object.name || object.parent!.name).toBe(name);
    }
  });

  it("leaves out the pictures on the walls it's seen through, as it's turned", () => {
    const { scene, key } = opened();
    for (const load of loaded) load();
    const visible = () => ["poster", "neon", "clock", "way out"].filter((name) => scene.getObjectByName(name)!.visible);
    expect(visible()).toEqual(["poster", "clock"]);
    for (let turn = 0; turn < 12; turn++) key("ArrowRight");
    expect(visible()).toEqual(["neon", "way out"]);
  });

  it("marks a shot's camera, reaching to its picture at the point it looks at", () => {
    const { room, scene } = opened();
    const marks = scene.getObjectByName("marks")!;
    const [sight, body, look] = marks.children as [CameraHelper, Object3D, Object3D];
    expect(marks.visible).toBe(false);
    for (const view of views) {
      for (const wider of [1, 1.6]) {
        const camera = { ...view.camera, vertical_fov: Math.min(view.camera.vertical_fov * wider, 120) };
        const aspect = view.width / view.height;
        room.mark(camera, aspect);
        scene.updateMatrixWorld(true);
        const own = new PerspectiveCamera();
        own.aspect = aspect;
        aim(own, camera);
        own.updateMatrixWorld();
        const spots = sight.geometry.getAttribute("position");
        const corners = [["f1", -1, -1], ["f2", 1, -1], ["f3", -1, 1], ["f4", 1, 1]] as const;
        for (const [corner, x, y] of corners) {
          const at = new Vector3().fromBufferAttribute(spots, sight.pointMap[corner][0]).applyMatrix4(sight.matrixWorld);
          at.project(own);
          expect(Math.hypot(at.x - x, at.y - y), `${view.name}, ${corner}`).toBeLessThan(0.001);
        }
        expect(body.position.toArray()).toEqual(camera.position);
        expect(look.position.toArray()).toEqual(camera.look_at);
      }
    }
    expect(marks.visible).toBe(true);
    // Its lines but for the crosses in the middle of its pictures.
    const { count } = sight.geometry.drawRange;
    const drawn = Object.keys(sight.pointMap).filter((point) => sight.pointMap[point].some((each) => each < count));
    expect(drawn.sort().join(" ")).toBe("c f1 f2 f3 f4 n1 n2 n3 n4 p t u1 u2 u3");

    room.mark(null, 1);
    expect(marks.visible).toBe(false);
  });

  it("turns as it's dragged, drawing once a frame, and stays over the floor", () => {
    const { drag, eye, around, renderer } = opened();
    const [before, { far, high }] = [eye(), around()];
    renderer.render.mockClear();

    drag([[20, 0], [20, 0], [20, 0]]);
    expect(renderer.render).not.toHaveBeenCalled();
    nextFrame();
    expect(renderer.render).toHaveBeenCalledTimes(1);
    // The room goes with the hand, so it's seen from farther to the left.
    expect(eye()[0]).toBeLessThan(before[0]);
    expect(around().far).toBeCloseTo(far);
    expect(around().high).toBeCloseTo(high);

    drag([[0, 5000]]);
    expect(around().high).toBeCloseTo(90);
    drag([[0, -5000]]);
    expect(around().high).toBeCloseTo(2);
  });

  it("comes no nearer and goes no farther than there's something to see, and turns round a point in the room", () => {
    const { wheel, drag, eye, around, place } = opened();
    const { far } = around();
    drag([]);
    for (let turn = 0; turn < 200; turn++) wheel(100);
    expect(around().far).toBeCloseTo(2 * far);
    for (const way of [-1, 1]) {
      drag([[way * 9000, way * 9000]], 2);
      place.current!.middle.forEach((each, axis) => {
        expect(each).toBeGreaterThanOrEqual(0);
        expect(each).toBeLessThanOrEqual(parts.room.size[axis]);
      });
      expect(around().far).toBeCloseTo(2 * far);
      expect(eye()[2]).toBeGreaterThan(0);
    }
    for (let turn = 0; turn < 200; turn++) wheel(-100);
    expect(around().far).toBeCloseTo(0.5);
  });

  it("fits the room in a new size until it's turned, and is seen from where it was left when it's opened again", () => {
    const { room, eye, key, place } = opened();
    room.resize(150, 300);
    const narrow = startView(parts.room.size, 0.5);
    expect(new Vector3(...eye()).distanceTo(new Vector3(...narrow.eye))).toBeLessThan(0.001);
    expect(place.current).toBeNull();

    key("ArrowLeft");
    const left = place.current!;
    expect(left.eye).toEqual(eye());
    room.resize(WIDTH, HEIGHT);
    expect(eye()).toEqual(left.eye);

    const again = opened(left);
    expect(new Vector3(...again.eye()).distanceTo(new Vector3(...left.eye))).toBeLessThan(0.001);
    again.key("Home");
    expect(again.place.current).toBeNull();
    const start = startView(parts.room.size, WIDTH / HEIGHT);
    expect(new Vector3(...again.eye()).distanceTo(new Vector3(...start.eye))).toBeLessThan(0.001);
  });

  it("is seen whole from where it was left in a larger room", () => {
    const far = opened().around().far;
    const [x, y, z] = parts.room.size;
    const { around, key } = opened({ eye: [x / 2, -20 * y, 10 * z], middle: [x / 2, y / 2, z / 2] });
    // No farther than it can be zoomed out to, which everything's seen from.
    expect(around().far).toBeCloseTo(2 * far);
    key("ArrowLeft");
    expect(around().far).toBeCloseTo(2 * far);
  });

  it("leaves the wheel to the page until it's pressed, and once the mouse has left it, but for a trackpad's pinch", () => {
    const { wheel, drag, leave, around } = opened();
    const { far } = around();
    expect(wheel(-100)).toBe(true);
    expect(around().far).toBe(far);
    expect(wheel(-10, { ctrlKey: true })).toBe(false);
    const pinched = around().far;
    expect(pinched).toBeLessThan(far);
    drag([]);
    expect(wheel(-100)).toBe(false);
    const near = around().far;
    expect(near).toBeLessThan(pinched);
    leave();
    expect(wheel(-100)).toBe(true);
    expect(around().far).toBe(near);
  });

  it("leaves a finger up or down to the page, and is as it was once the browser takes it to scroll", () => {
    const { canvas, finger, key, eye, place } = opened();
    expect(canvas.style.touchAction).toBe("pan-y");
    const start = eye();
    finger("pointercancel");
    expect(new Vector3(...eye()).distanceTo(new Vector3(...start))).toBeLessThan(0.001);
    expect(place.current).toBeNull();

    key("ArrowLeft");
    const turned = eye();
    finger("pointercancel");
    expect(new Vector3(...eye()).distanceTo(new Vector3(...turned))).toBeLessThan(0.001);
    finger("pointerup");
    expect(new Vector3(...eye()).distanceTo(new Vector3(...turned))).toBeGreaterThan(0.5);
  });

  it("takes the keys that turn and zoom it, alone", () => {
    const { key, around, eye } = opened();
    const { far, high } = around();
    const [across] = eye();
    expect(key("ArrowLeft")).toBe(false);
    expect(eye()[0]).toBeLessThan(across);
    expect(key("ArrowUp")).toBe(false);
    expect(around().high).toBeCloseTo(high + 10);
    expect(key("+")).toBe(false);
    expect(around().far).toBeCloseTo(far * 0.8);
    expect(key("-")).toBe(false);
    expect(around().far).toBeCloseTo(far);

    const now = eye();
    for (const held of ["ctrlKey", "altKey", "metaKey"]) expect(key("ArrowLeft", { [held]: true })).toBe(true);
    expect(key("Tab")).toBe(true);
    expect(eye()).toEqual(now);
  });

  /** A set's own room, whose things can be pressed: what was told of that, and what a mouse or a finger does in it. */
  function openedSet() {
    const pressed = vi.fn();
    const set = opened(null, { pressed });
    const { canvas, page, camera, room } = set;
    /** Where a point of the set is in the window. */
    const at = (point: Point): [number, number] => {
      camera.updateMatrixWorld();
      const { x, y } = new Vector3(...point).project(camera);
      return [((x + 1) / 2) * WIDTH + 30, ((1 - y) / 2) * HEIGHT + 50];
    };
    const tell = (to: EventTarget, type: string, [clientX, clientY]: [number, number], about: object) =>
      to.dispatchEvent(Object.assign(new Event(type, { cancelable: true }), { clientX, clientY, pageX: clientX, pageY: clientY, ...about }));
    const pointer = (kind: "mouse" | "touch", about: object = {}) => {
      const own = { pointerId: kind === "mouse" ? 1 : 2, pointerType: kind, button: 0, isPrimary: true, ...about };
      return {
        down: (to: [number, number]) => tell(canvas, "pointerdown", to, own),
        move: (to: [number, number]) => tell(page, "pointermove", to, own),
        up: (to: [number, number]) => tell(page, "pointerup", to, own),
        cancel: (to: [number, number]) => tell(canvas, "pointercancel", to, own),
      };
    };
    const named = (name: string) => parts.parts.findIndex((part) => part.name === name);
    const centerOf = (name: string) => parts.parts[named(name)].center;
    room.choose([named("bench")]);
    return { ...set, pressed, at, pointer, named, centerOf };
  }
  const beside = ([x, y]: [number, number], [across, down]: [number, number]): [number, number] => [x + across, y + down];

  it("has what's at a place on the canvas, the nearest first, and what's beside it where there's nothing", () => {
    const { room, at, centerOf, named, eye } = openedSet();
    const namesAt = (place: [number, number]) =>
      room.partsAt(beside(place, [-30, -50])).map((index) => parts.parts[index].name);
    // Not a picture until its image is there.
    expect(namesAt(at(centerOf("clock")))).not.toContain("clock");
    for (const load of loaded) load();
    expect(namesAt(at(centerOf("bench")))).toEqual(["bench"]);
    // The lamp, and the cabinet put where it's seen right behind it, half a metre up.
    const [cabinet, lamp] = ["cabinet", "lamp"].map((name) => parts.parts[named(name)]);
    const [from, over] = [new Vector3(...eye()), new Vector3(...lamp.center)];
    const behind = from.clone().addScaledVector(over.clone().sub(from), (from.z - 0.5) / (from.z - over.z));
    room.furnish(parts.room, [{ ...cabinet, center: behind.toArray() }, lamp]);
    expect(room.partsAt(beside(at(lamp.center), [-30, -50]))).toEqual([1, 0]);

    room.furnish(parts.room, parts.parts);
    const [x, y] = at([3.3, 1.9, 0]);
    expect(namesAt([x, y + 16])).toEqual(["bench"]);
    expect(namesAt([x, y + 60])).toEqual([]);
    // A picture on a wall that's looked through isn't there.
    expect(namesAt(at(centerOf("clock")))).toContain("clock");
    expect(namesAt(at(centerOf("way out")))).not.toContain("way out");
  });

  it("turns with a drag from what's chosen too, and presses nothing by it", () => {
    const { at, pointer, centerOf, pressed, eye } = openedSet();
    for (const from of ["cabinet", "bench"]) {
      const before = eye();
      const mouse = pointer("mouse");
      const start = at(centerOf(from));
      mouse.down(start);
      mouse.move(beside(start, [2, 2]));
      expect(eye()).toEqual(before);
      mouse.move(beside(start, [40, 0]));
      mouse.up(beside(start, [40, 0]));
      expect(eye()).not.toEqual(before);
    }
    expect(pressed).not.toHaveBeenCalled();
  });

  it("tells what a press is on, and whether it's where the last one was", () => {
    const { at, pointer, centerOf, pressed, named, place } = openedSet();
    const press = (kind: "mouse" | "touch", to: [number, number]) => {
      const one = pointer(kind);
      one.down(to);
      one.move(beside(to, kind === "mouse" ? [2, 0] : [6, 0]));
      one.up(to);
      return pressed.mock.lastCall;
    };
    const cabinet = at(centerOf("cabinet"));
    expect(press("mouse", cabinet)).toEqual([[named("cabinet")], false]);
    expect(press("mouse", beside(cabinet, [5, 0]))).toEqual([[named("cabinet")], true]);
    // On what's chosen too.
    expect(press("mouse", at(centerOf("bench")))).toEqual([[named("bench")], false]);
    expect(press("touch", cabinet)).toEqual([[named("cabinet")], false]);
    expect(place.current).toBeNull();
    // After a drag from there, it's the first again.
    const mouse = pointer("mouse");
    expect(press("mouse", cabinet)).toEqual([[named("cabinet")], true]);
    mouse.down(cabinet);
    for (const across of [30, 0]) mouse.move(beside(cabinet, [across, 0]));
    mouse.up(cabinet);
    expect(press("mouse", cabinet)).toEqual([[named("cabinet")], false]);
    // A mouse is held stiller than a finger.
    pressed.mockClear();
    mouse.down(cabinet);
    mouse.move(beside(cabinet, [5, 0]));
    mouse.up(beside(cabinet, [5, 0]));
    expect(pressed).not.toHaveBeenCalled();
    expect(press("mouse", cabinet)).toBeDefined();
    // The press is over, and the right button is the room's.
    pressed.mockClear();
    mouse.up(cabinet);
    const right = pointer("mouse", { button: 2 });
    right.down(cabinet);
    right.up(cabinet);
    expect(pressed).not.toHaveBeenCalled();
  });

  it("presses with no finger that turns, scrolls or is one of two", () => {
    const { at, pointer, centerOf, pressed, eye, place } = openedSet();
    const bench = at(centerOf("bench"));
    const before = eye();
    const finger = pointer("touch");
    finger.down(bench);
    finger.move(beside(bench, [60, 0]));
    finger.up(beside(bench, [60, 0]));
    expect(eye()).not.toEqual(before);

    const turned = place.current;
    finger.down(bench);
    finger.move(beside(bench, [0, -6]));
    finger.cancel(beside(bench, [0, -6]));
    finger.up(beside(bench, [0, -6]));
    expect(place.current).toEqual(turned);

    const other = pointer("touch", { pointerId: 3, isPrimary: false });
    finger.down(bench);
    other.down(beside(bench, [50, 0]));
    other.up(beside(bench, [50, 0]));
    finger.up(bench);
    expect(pressed).not.toHaveBeenCalled();
  });

  it("marks what's chosen and what goes along, wherever it's moved to, over whatever is in front", () => {
    const { room, scene, named } = openedSet();
    const marks = () => scene.getObjectByName("chosen")!.children as Mesh<never, MeshBasicMaterial>[];
    room.choose([named("cabinet"), named("post")]);
    const moved = parts.parts.map((part) => (part.name === "cabinet" ? { ...part, center: [1, 2, 0.5] as Point } : part));
    room.furnish(parts.room, moved);
    const places = marks().map(({ position, scale }) => [position.toArray(), scale.toArray()]);
    // Over what's drawn before, turned as it is, and with its edges over its color.
    const [cabinet] = parts.parts.flatMap((part) => (part.name === "cabinet" && part.kind === "box" ? [part] : []));
    expect(marks().map(({ renderOrder }) => renderOrder)).toEqual([1, 1, 1]);
    for (const { rotation } of marks().slice(0, 2)) expect(rotation.z).toBeCloseTo((-cabinet.turn * Math.PI) / 180);
    // The one that's chosen has its color over it too.
    expect(places).toEqual([
      [[1, 2, 0.5], [1.2, 0.5, 1]], [[1, 2, 0.5], [1.2, 0.5, 1]], [[0.7, 3.6, 1.1], [0.2, 2.2, 0.2]],
    ]);
    for (const { material } of marks()) expect(material.depthTest).toBe(false);
    room.choose([]);
    expect(marks()).toEqual([]);
  });

  it("is drawn again as it's furnished, and as something is chosen, and lets go of its marks' materials", () => {
    const { room, renderer, scene, named } = openedSet();
    nextFrame();
    for (const change of [() => room.furnish(parts.room, parts.parts), () => room.choose([named("cabinet")])]) {
      renderer.render.mockClear();
      change();
      nextFrame();
      expect(renderer.render).toHaveBeenCalledTimes(1);
    }
    const [held, gone] = [new Set<unknown>(), new Set<unknown>()];
    for (const { material } of scene.getObjectByName("chosen")!.children as Mesh<never, MeshBasicMaterial>[]) {
      held.add(material);
      material.addEventListener("dispose", () => gone.add(material));
    }
    room.dispose();
    expect(held.size).toBe(2);
    expect(gone).toEqual(held);
  });

  it("turns with the first pixel where nothing can be pressed", () => {
    const { drag, eye } = opened();
    const before = eye();
    drag([[2, 0]]);
    expect(eye()).not.toEqual(before);
  });

  it("tells of no press once it's let go of", () => {
    const { room, at, pointer, centerOf, pressed, heard } = openedSet();
    const bench = at(centerOf("bench"));
    const mouse = pointer("mouse");
    expect(heard().length).toBeGreaterThan(8);
    room.dispose();
    expect(heard()).toEqual([]);
    for (const across of [0, 40]) {
      mouse.down(bench);
      mouse.move(beside(bench, [across, 0]));
      mouse.up(beside(bench, [across, 0]));
    }
    expect(pressed).not.toHaveBeenCalled();
  });

  it("is seen whole as the room is made larger, and is seen from where it was turned to after a smaller one", () => {
    const { room, eye, key, place, camera } = openedSet();
    const sized = (size: Point) => room.furnish({ ...parts.room, size }, parts.parts);
    sized([30, 40, 8]);
    const large = startView([30, 40, 8], WIDTH / HEIGHT);
    expect(new Vector3(...eye()).distanceTo(new Vector3(...large.eye))).toBeLessThan(0.001);
    expect(camera.far).toBeGreaterThan(new Vector3(...eye()).distanceTo(new Vector3(0, 40, 0)));
    // Which it's drawn with by then.
    camera.updateMatrixWorld();
    expect(new Vector3(0, 40, 0).project(camera).z).toBeLessThan(1);
    sized([9, 12, 3]);
    expect(place.current).toBeNull();

    key("ArrowLeft");
    const turned = { eye: eye(), kept: place.current };
    // As 12 is typed, by way of 1.
    sized([9, 1, 3]);
    expect(turned.eye[1] - eye()[1]).toBeCloseTo(5);
    expect(place.current).toEqual(turned.kept);
    sized([9, 12, 3]);
    expect(new Vector3(...eye()).distanceTo(new Vector3(...turned.eye))).toBeLessThan(0.001);
  });

  it("lets go of its marks, and listens no more", () => {
    const { room, scene, drag, wheel, key, renderer } = opened();
    room.mark(views[0].camera, 16 / 9);
    nextFrame();
    renderer.render.mockClear();
    const held = new Set<unknown>();
    const gone = new Set<unknown>();
    for (const each of scene.getObjectByName("marks")!.children as Mesh[]) {
      for (const one of [each.geometry, each.material].flat()) {
        held.add(one);
        one.addEventListener("dispose", () => gone.add(one));
      }
    }

    room.dispose();
    drag([[50, 0]]);
    expect(wheel(-100)).toBe(true);
    expect(key("ArrowLeft")).toBe(true);
    nextFrame();

    expect(gone).toEqual(held);
    expect(renderer.render).not.toHaveBeenCalled();
    expect(renderer.forceContextLoss).toHaveBeenCalledTimes(1);
  });
});
