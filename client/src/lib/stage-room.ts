import {
  BoxGeometry,
  CameraHelper,
  Group,
  MathUtils,
  Mesh,
  MeshBasicMaterial,
  PerspectiveCamera,
  SphereGeometry,
  Vector3,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

import type { Point, StagingCamera, WallPicture } from "./api";
import { aim, drawOn, plain, type StageParts, type StageRenderer, type StageScene } from "./stage-scene";

/*
 * A staging's room (src/lib/stage-scene.ts) looked at from outside and turned by hand, with a shot's camera marked in
 * it. It's only looked at: what's in it is moved on the plan (src/lib/staging.ts). three's OrbitControls has the
 * pointers, the pinch and the wheel; what's here is where it starts, how far it goes, and what it leaves to the page.
 */

/** How much of the room is seen from top to bottom, in degrees. */
const FOV = 40;
/** Where it's first seen from: from the entrance's side, so far to the right and up, in degrees. */
const RIGHT = 25;
const ABOVE = 38;
/** How much farther than the room just fits it's first seen from. */
const SPARE = 1.05;
/** The nearest it's looked at from, in metres, and the lowest, in degrees from straight above: over the floor. */
const NEAREST = 0.5;
const LOWEST = 88;
/** How far an arrow key turns it, sideways and up or down, in degrees, and how much nearer + brings it. */
const TURN = 15;
const TILT = 10;
const NEARER = 0.8;
/** How large the marks at the camera and at the point it looks at are, as shares of how far away they are. */
const CAMERA_MARK = 0.024;
const LOOK_MARK = 0.009;

/** Where the room is looked at from, and the point in it that it turns round. */
export type Viewpoint = { eye: Point; middle: Point };

export type Room = {
  show: StageScene["show"];
  /** Marks this camera in the room, whose picture is so many times as wide as high; null for none. */
  mark: (camera: StagingCamera | null, aspect: number) => void;
  /** Goes back to the view it opens on. */
  startAgain: () => void;
  resize: (width: number, height: number) => void;
  dispose: () => void;
};

/**
 * The view it opens on: the whole room, as large as a picture so many times as wide as high shows it, from the
 * entrance's side and above. Its left, right and back are where the plan has them.
 */
export function startView([width, depth, height]: Point, aspect: number): Viewpoint {
  const middle = new Vector3(width, depth, height).divideScalar(2);
  const [right, above] = [RIGHT, ABOVE].map(MathUtils.degToRad);
  const back = new Vector3(Math.sin(right) * Math.cos(above), -Math.cos(right) * Math.cos(above), Math.sin(above));
  const across = new Vector3(Math.cos(right), Math.sin(right), 0);
  const up = back.clone().cross(across);
  const down = Math.tan(MathUtils.degToRad(FOV / 2));
  let distance = 0;
  for (const x of [-1, 1]) {
    for (const y of [-1, 1]) {
      for (const z of [-1, 1]) {
        const corner = new Vector3(x, y, z).multiply(middle);
        const [aside, over] = [Math.abs(corner.dot(across)) / (down * aspect), Math.abs(corner.dot(up)) / down];
        distance = Math.max(distance, corner.dot(back) + Math.max(aside, over));
      }
    }
  }
  return { eye: middle.clone().addScaledVector(back, distance * SPARE).toArray(), middle: middle.toArray() };
}

/**
 * The room on a canvas, turned and zoomed by hand; null where the browser can't. urlOf, lost and renderer are as in
 * drawOn. colour: of the marks, as CSS writes it. place: where it's seen from, read as it opens and kept up to date as
 * it's turned; null while it's as it opened.
 */
export function openRoom(
  canvas: HTMLCanvasElement,
  parts: StageParts,
  urlOf: (part: WallPicture) => string,
  { lost, colour, place }: { lost: (lost: boolean) => void; colour: string; place: { current: Viewpoint | null } },
  renderer?: (canvas: HTMLCanvasElement) => StageRenderer | null,
): Room | null {
  const drawing = drawOn(canvas, parts, urlOf, lost, renderer);
  if (!drawing) return null;
  const { stage, camera, drawSoon } = drawing;
  const { size } = parts.room;
  const [least, most] = [new Vector3(), new Vector3(...size)];

  // The shot's camera: a pyramid from it to its picture at the point it looks at, which things stand in front of, and a
  // mark at each of the two, which nothing hides.
  const shot = new PerspectiveCamera();
  const sight = new CameraHelper(shot);
  const lines = plain(colour);
  sight.setColors(lines, lines, lines, lines, lines);
  // Without the crosses in the middle of its pictures, which are its last lines.
  sight.geometry.setDrawRange(0, 42);
  // Its bounds are those of the first camera it's drawn for.
  sight.frustumCulled = false;
  const solid = new MeshBasicMaterial({ color: lines, depthTest: false });
  const body = new Mesh(new BoxGeometry(0.8, 1, 1.5), solid);
  const look = new Mesh(new SphereGeometry(1, 24, 12), solid);
  body.renderOrder = look.renderOrder = 1;
  const marks = new Group();
  marks.name = "marks";
  marks.add(sight, body, look);
  marks.visible = false;
  stage.scene.add(marks);

  /** What goes by where it's seen from. */
  const seen = () => {
    stage.seenFrom(camera.position);
    body.scale.setScalar(CAMERA_MARK * camera.position.distanceTo(body.position));
    look.scale.setScalar(LOOK_MARK * camera.position.distanceTo(look.position));
    drawSoon();
  };

  // The wheel scrolls the page until the room is pressed, and again once the mouse has left it: a scroll that begins
  // outside isn't caught as the room comes under the mouse. A trackpad's pinch, which comes as a wheel with Ctrl, always
  // zooms the room. Heard before the controls hear it.
  let pressed = false;
  const onWheel = (event: WheelEvent) => {
    if (!event.ctrlKey && !pressed) event.stopImmediatePropagation();
  };
  const onLeft = () => (pressed = false);
  canvas.addEventListener("pointerleave", onLeft);
  canvas.addEventListener("wheel", onWheel, { capture: true, passive: true });

  camera.fov = FOV;
  camera.near = 0.05;
  // The controls read which way is up as they're made.
  camera.up.set(0, 0, 1);
  const controls = new OrbitControls(camera, canvas);
  // They keep every touch from the page: a finger up or down scrolls it all the same.
  canvas.style.touchAction = "pan-y";
  controls.minDistance = NEAREST;
  controls.maxPolarAngle = MathUtils.degToRad(LOWEST);
  const onChange = () => {
    // The point it turns round stays in the room, and the eye with it.
    const inside = controls.target.clone().clamp(least, most);
    camera.position.add(inside).sub(controls.target);
    controls.target.copy(inside);
    place.current = { eye: camera.position.toArray(), middle: controls.target.toArray() };
    seen();
  };
  controls.addEventListener("change", onChange);
  const goTo = ({ eye, middle }: Viewpoint) => {
    camera.position.set(...eye);
    controls.target.set(...middle);
    controls.update();
  };
  const startAgain = () => {
    goTo(startView(size, camera.aspect));
    place.current = null;
    seen();
  };
  if (place.current) goTo(place.current);

  // A finger that turns out to scroll the page is heard until the browser takes it, and has turned nothing.
  let held: Viewpoint | null = null;
  const onPressed = () => {
    held = place.current;
    pressed = true;
  };
  const onTaken = () => (held ? goTo(held) : startAgain());
  canvas.addEventListener("pointerdown", onPressed);
  canvas.addEventListener("pointercancel", onTaken);

  const keys: Record<string, () => void> = {
    ArrowLeft: () => controls.rotateLeft(MathUtils.degToRad(TURN)),
    ArrowRight: () => controls.rotateLeft(-MathUtils.degToRad(TURN)),
    ArrowUp: () => controls.rotateUp(MathUtils.degToRad(TILT)),
    ArrowDown: () => controls.rotateUp(-MathUtils.degToRad(TILT)),
    "+": () => controls.dollyIn(NEARER),
    // The same key without Shift.
    "=": () => controls.dollyIn(NEARER),
    "-": () => controls.dollyOut(NEARER),
    Home: startAgain,
  };
  const onKey = (event: KeyboardEvent) => {
    const press = keys[event.key];
    if (!press || event.ctrlKey || event.altKey || event.metaKey) return;
    event.preventDefault();
    press();
  };
  canvas.addEventListener("keydown", onKey);

  return {
    show(people, props) {
      stage.show(people, props);
      drawSoon();
    },
    mark(to, aspect) {
      marks.visible = to !== null;
      if (to) {
        body.position.set(...to.position);
        look.position.set(...to.look_at);
        shot.aspect = aspect;
        shot.far = body.position.distanceTo(look.position);
        shot.near = shot.far / 10;
        aim(shot, to);
        shot.updateMatrixWorld();
        sight.update();
        body.quaternion.copy(shot.quaternion);
      }
      seen();
    },
    startAgain,
    resize(width, height) {
      if (width <= 0 || height <= 0) return;
      camera.aspect = width / height;
      const { eye, middle } = startView(size, camera.aspect);
      controls.maxDistance = 2 * new Vector3(...eye).distanceTo(new Vector3(...middle));
      camera.far = controls.maxDistance + most.length();
      // Once it's turned, it stays where it is, but for one kept from a larger room, which comes as near as this one
      // is seen from.
      if (!place.current) startAgain();
      else if (controls.getDistance() > controls.maxDistance) controls.update();
      drawing.resize(width, height);
    },
    dispose() {
      canvas.removeEventListener("wheel", onWheel, { capture: true });
      canvas.removeEventListener("pointerleave", onLeft);
      canvas.removeEventListener("pointerdown", onPressed);
      canvas.removeEventListener("pointercancel", onTaken);
      canvas.removeEventListener("keydown", onKey);
      controls.dispose();
      for (const one of [sight, solid, body.geometry, look.geometry]) one.dispose();
      drawing.dispose();
    },
  };
}
