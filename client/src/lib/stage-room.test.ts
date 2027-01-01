import {
  type CameraHelper,
  Box3,
  Mesh,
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
  function opened(at: Viewpoint | null = null) {
    const page = Object.assign(new EventTarget(), { activeElement: null as unknown });
    const canvas = Object.assign(new EventTarget(), {
      ownerDocument: page,
      style: { touchAction: "" },
      clientWidth: WIDTH,
      clientHeight: HEIGHT,
      setPointerCapture: vi.fn(),
      releasePointerCapture: vi.fn(),
    });
    const renderer = {
      setPixelRatio: vi.fn(),
      setSize: vi.fn(),
      render: vi.fn<StageRenderer["render"]>(),
      forceContextLoss: vi.fn(),
      dispose: vi.fn(),
    };
    const place = { current: at };
    const told = { lost: vi.fn(), colour: "rgb(245, 181, 68)", place };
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
      /** Where the eye is now, and where it is around the middle of what's seen: how far, and how high, in degrees. */
      eye: () => camera.position.toArray(),
      around: () => {
        const from = camera.position.clone().sub(new Vector3(...(place.current?.middle ?? middleOf(parts.room.size))));
        return { far: from.length(), high: (Math.asin(from.z / from.length()) * 180) / Math.PI };
      },
      drag: (moves: [number, number][], button = 0) => {
        const mouse = { pointerId: 1, pointerType: "mouse", button };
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
