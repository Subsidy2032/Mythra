import {
  BackSide,
  BoxGeometry,
  type BufferGeometry,
  CapsuleGeometry,
  Color,
  CylinderGeometry,
  DirectionalLight,
  EdgesGeometry,
  Group,
  HemisphereLight,
  LinearSRGBColorSpace,
  LineBasicMaterial,
  LineSegments,
  Matrix4,
  Mesh,
  MeshBasicMaterial,
  MeshLambertMaterial,
  PerspectiveCamera,
  PlaneGeometry,
  Scene,
  SphereGeometry,
  type Texture,
  TextureLoader,
  Vector3,
  WebGLRenderer,
} from "three";

import type { BodyPart, BoxPart, LocationParts, SetPart, StagedPerson, StagingCamera, StagingParts, WallPicture } from "./api";
import type { Shape } from "./staging";

/*
 * A staging, or a set alone, drawn in the browser with three, from the parts the server gives (StageParts), or a set as
 * it's changed by hand, from the same parts with those changes in them (partsOf in set.ts). What things
 * look like is said there: nothing here has a colour, a size or a limb of its own, only how three is told each kind of
 * part. The server draws the same parts itself, for the pictures the image model is given (server/production/render.py),
 * and stage-scene.test.ts holds the two together. Where they can still differ is in docs/client.md (Tests).
 *
 * three takes the staging's coordinates as they are (metres, z up). Its turns are counterclockwise seen from above, and
 * the staging's are clockwise.
 *
 * Colours are the plain numbers they're written as, going in and coming out: the server multiplies them by the light
 * without converting them first, so three is told that they're linear already.
 */

const UP = new Vector3(0, 0, 1);
const ALONG_Y = new Vector3(0, 1, 0);
/** The flat sides something round is drawn with: enough to look round, and too many for a turn to get an edge line. */
const SIDES = 48;
/** How much nearer its wall a picture is than one it's under, in metres, and how far in all: they hang 12 mm off it. */
const UNDER = 0.002;
const MOST_UNDER = 0.01;
/** Surfaces are drawn as if a little farther away, so the lines and the pictures on them are in front. */
const BEHIND_LINES = { polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 };

/** What's drawn: a staging's parts, or a location's set's alone, which has no one to draw. */
export type StageParts = LocationParts & Partial<Pick<StagingParts, "bodies">>;

/** Something of a set as it's drawn: a shape, or a picture on a wall, with its edges lined. */
export type Piece = Mesh<BufferGeometry, MeshLambertMaterial | MeshBasicMaterial>;

export type StageScene = {
  scene: Scene;
  /**
   * Puts this room, and this in it, in place of what was there. What there was before is only moved, and made another size
   * or colour, so it can be done with every step of a drag.
   */
  furnish: (room: StageParts["room"], parts: SetPart[]) => void;
  /** What each of the set's parts is drawn as, by its place among them; none for a placed prop, which show tells of. */
  pieces: () => (Piece | undefined)[];
  /** Puts these people and placed props in the scene, in place of those that were there. */
  show: (people: StagedPerson[], props?: BoxPart[]) => void;
  /**
   * Leaves out the wall pictures whose backs are towards someone who looks from here. From outside, the walls between
   * them and the room aren't drawn, and what hangs on those would be left in the air. In the room there are none, so a
   * shot's own view needs no telling.
   */
  seenFrom: (eye: Vector3) => void;
  /** Lets go of everything that was made for it. */
  dispose: () => void;
};

/**
 * The parts as a scene, of the set itself: who and which props a staging put there is told by show. load gives the
 * reference image a wall picture is cut out of as a texture, and calls loaded once it's there. It's asked once for each
 * image, and the pictures cut out of one are hidden until it's there.
 */
export function stageScene(parts: StageParts, load: (part: WallPicture, loaded: () => void) => Texture): StageScene {
  // Everything that has to be let go of: three keeps it on the graphics card.
  const made: { dispose: () => void }[] = [];
  const keep = <T extends { dispose: () => void }>(one: T): T => {
    made.push(one);
    return one;
  };
  const shaded = (colour: string) => keep(new MeshLambertMaterial({ color: plain(colour), ...BEHIND_LINES }));
  const glowing = (colour: string) => keep(new MeshBasicMaterial({ color: plain(colour), ...BEHIND_LINES }));

  const { light, edges, background } = parts.look;
  const scene = new Scene();
  scene.background = plain(background);
  // A surface's light is divided by pi in three, and isn't in render.py.
  const sky = new HemisphereLight(grey(light.sky), grey(light.ground), Math.PI);
  sky.position.copy(UP);
  const side = new DirectionalLight(grey(1), light.side * Math.PI);
  side.position.set(...light.direction);
  scene.add(sky, side);

  const line = keep(new LineBasicMaterial({ color: plain(edges.colour) }));
  const roomLine = keep(new LineBasicMaterial({ color: plain(edges.room_colour) }));
  const edgesOf = (shape: BufferGeometry) => keep(new EdgesGeometry(shape, edges.degrees));

  // Every box is one cube, every cylinder one cylinder and every picture one square, each with its edges, made as large as
  // it is: as something is moved, made another size or given another colour by hand, nothing is made anew.
  const cube = keep(new BoxGeometry(1, 1, 1));
  const round = keep(new CylinderGeometry(1, 1, 1, SIDES));
  const [cubeEdges, roundEdges, squareEdges] = [cube, round, keep(new PlaneGeometry(1, 1))].map(edgesOf);

  // The room is a cube seen from inside. three's sides of a box are its right, left, back, front, top and bottom.
  const [wall, ceiling, floor] = [parts.room.walls, parts.room.ceiling, parts.room.floor].map(shaded);
  for (const material of [wall, ceiling, floor]) material.side = BackSide;
  const room = new Mesh(cube, [wall, wall, wall, wall, ceiling, floor]);
  room.name = "room";
  room.add(new LineSegments(cubeEdges, roomLine));
  scene.add(room);

  // What stands in the set, and a staging's props: as many as were ever there at once.
  type Solid = { mesh: Piece; lines: LineSegments; shaded: MeshLambertMaterial; glowing: MeshBasicMaterial };
  const solidAt = (solids: Solid[], place: number, part: Shape): Piece => {
    const made = () => {
      const [lines, own] = [new LineSegments(cubeEdges, line), { shaded: shaded(part.colour), glowing: glowing(part.colour) }];
      const mesh: Piece = new Mesh(cube, own.shaded);
      mesh.add(lines);
      return { mesh, lines, ...own };
    };
    const { mesh, lines, ...own } = (solids[place] ??= made());
    mesh.name = part.name;
    mesh.position.set(...part.center);
    mesh.material = part.glow ? own.glowing : own.shaded;
    mesh.material.color.copy(plain(part.colour));
    if (part.kind === "box") {
      [mesh.geometry, lines.geometry] = [cube, cubeEdges];
      mesh.scale.set(...part.size);
      mesh.rotation.set(0, 0, turned(part.turn));
    } else {
      [mesh.geometry, lines.geometry] = [round, roundEdges];
      mesh.scale.set(part.radius, part.height, part.radius);
      // Upright: three's stand along y.
      mesh.rotation.set(Math.PI / 2, 0, 0);
    }
    return mesh;
  };

  type Picture = { mesh: Mesh<PlaneGeometry, MeshBasicMaterial>; part: WallPicture };
  const images = new Map<string, { texture: Texture | null; there: boolean }>();
  const pictures = new Map<string, Picture>();
  const imageOf = ({ image, take }: WallPicture) => JSON.stringify([image, take]);
  let eye: Vector3 | null = null;
  const showPictures = () => {
    for (const { mesh, part } of pictures.values()) {
      const [center, inward] = [new Vector3(...part.center), new Vector3(...part.inward)];
      const faces = !eye || eye.clone().sub(center).dot(inward) > 0;
      mesh.visible = faces && !!images.get(imageOf(part))?.there;
    }
  };
  /** The picture of a sign: the same one for as long as it's cut out of the same place. */
  const pictureOf = (part: WallPicture): Picture["mesh"] => {
    const key = JSON.stringify([part.name, imageOf(part), part.crop]);
    const made = () => {
      const mesh = new Mesh(keep(new PlaneGeometry(1, 1)), keep(new MeshBasicMaterial()));
      crop(mesh.geometry, part.crop);
      mesh.name = part.name;
      mesh.add(new LineSegments(squareEdges, line));
      mesh.setRotationFromMatrix(new Matrix4().makeBasis(new Vector3(...part.across), UP, new Vector3(...part.inward)));
      return mesh;
    };
    const mesh = pictures.get(key)?.mesh ?? made();
    pictures.set(key, { mesh, part });
    mesh.material.color.copy(grey(part.brightness));
    mesh.scale.set(...part.size, 1);
    return mesh;
  };
  /** Gives the pictures the image they're cut out of, which is asked for with the first of them. */
  const hang = (part: WallPicture, mesh: Picture["mesh"]) => {
    const image = images.get(imageOf(part)) ?? { texture: null, there: false };
    images.set(imageOf(part), image);
    const loaded = () => {
      image.there = true;
      showPictures();
    };
    image.texture ??= keep(load(part, loaded));
    mesh.material.map = image.texture;
  };

  const furniture = new Group();
  scene.add(furniture);
  const solids: Solid[] = [];
  let pieces: (Piece | undefined)[] = [];
  const furnish: StageScene["furnish"] = ({ size, ...colours }, now) => {
    room.scale.set(...size);
    room.position.set(size[0] / 2, size[1] / 2, size[2] / 2);
    for (const [material, colour] of [[wall, colours.walls], [ceiling, colours.ceiling], [floor, colours.floor]] as const) {
      material.color.copy(plain(colour));
    }
    const behind = stacked(now.flatMap((part) => (part.kind === "picture" ? [part] : [])));
    let shapes = 0;
    pieces = now.map((part) => {
      if (part.kind !== "picture") return part.kind === "box" && part.prop !== null ? undefined : solidAt(solids, shapes++, part);
      const mesh = pictureOf(part);
      mesh.position.set(...part.center).addScaledVector(new Vector3(...part.inward), -behind.get(part)!);
      return mesh;
    });
    furniture.clear();
    for (const piece of pieces) if (piece) furniture.add(piece);
    now.forEach((part, place) => part.kind === "picture" && hang(part, pieces[place] as Picture["mesh"]));
    showPictures();
  };
  furnish(parts.room, parts.parts);

  // Everyone in a pose is drawn from the same limbs, and everyone of a colour in the same material. The limbs are made
  // as someone is first shown in the pose: there are bodies for all that people can be put in.
  const bodies = new Map<number, { part: BodyPart; geometry: BufferGeometry }[]>();
  const bodyOf = (place: number) => {
    const body = bodies.get(place) ?? parts.bodies![place].parts.map((part) => ({ part, geometry: keep(limb(part)) }));
    bodies.set(place, body);
    return body;
  };
  const skins = new Map<string, MeshLambertMaterial>();
  const figureOf = (person: StagedPerson): Group => {
    const skin = skins.get(person.colour) ?? shaded(person.colour);
    skins.set(person.colour, skin);
    const figure = new Group();
    figure.name = person.name;
    figure.position.set(...person.position, 0);
    figure.rotation.z = turned(person.facing);
    for (const { part, geometry } of bodyOf(person.body)) figure.add(inPlace(new Mesh(geometry, skin), part));
    return figure;
  };
  const people = new Group();
  scene.add(people);

  const placedSolids: Solid[] = [];
  const props = new Group();
  scene.add(props);

  return {
    scene,
    furnish,
    pieces: () => pieces,
    show(staged, placed = []) {
      people.clear();
      for (const person of staged) people.add(figureOf(person));
      props.clear();
      for (const [place, prop] of placed.entries()) props.add(solidAt(placedSolids, place, prop));
    },
    seenFrom(from) {
      eye = from.clone();
      showPictures();
    },
    dispose() {
      for (const one of made) one.dispose();
    },
  };
}

/** Points three's camera as the server has it (Lens.through in render.py). Its aspect is whoever draws with it's. */
export function aim(camera: PerspectiveCamera, to: StagingCamera): void {
  const position = new Vector3(...to.position);
  const target = new Vector3(...to.look_at);
  const forward = target.clone().sub(position).normalize();
  camera.position.copy(position);
  // One that looks straight up or down has the back wall at the top of the picture.
  camera.up.copy(Math.abs(forward.z) < 0.999 ? UP : ALONG_Y);
  camera.lookAt(target);
  camera.fov = to.vertical_fov;
  camera.updateProjectionMatrix();
}

/** What a stage needs of three's renderer. */
export type StageRenderer = Pick<
  WebGLRenderer,
  "setPixelRatio" | "setSize" | "render" | "forceContextLoss" | "dispose"
>;

/** A scene that's drawn on a canvas, as this camera sees it. */
export type Drawing = {
  stage: StageScene;
  camera: PerspectiveCamera;
  /** Draws with the browser's next frame, once however much changes before it. */
  drawSoon: () => void;
  /** Draws at this size, in CSS pixels. */
  resize: (width: number, height: number) => void;
  /** Lets go of everything. The canvas can't be drawn on again. */
  dispose: () => void;
};

/**
 * The parts as a scene on a canvas; null where the browser can't.
 * urlOf: where the reference image a wall picture is cut out of is loaded from; one that can't be is left out.
 * lost: told when the browser takes the drawing away (true), as it can when the graphics card is needed elsewhere, and
 * when it's back (false). renderer: what draws, for tests, which have no WebGL.
 */
export function drawOn(
  canvas: HTMLCanvasElement,
  parts: StageParts,
  urlOf: (part: WallPicture) => string,
  lost: (lost: boolean) => void,
  renderer: (canvas: HTMLCanvasElement) => StageRenderer | null = webgl,
): Drawing | null {
  const drawing = renderer(canvas);
  if (!drawing) return null;

  const camera = new PerspectiveCamera();
  let frame: number | null = null;
  let over = false;
  const draw = () => {
    if (frame !== null) cancelAnimationFrame(frame);
    frame = null;
    drawing.render(stage.scene, camera);
  };
  const drawSoon = () => {
    if (!over) frame ??= requestAnimationFrame(draw);
  };

  const loader = new TextureLoader();
  const stage = stageScene(parts, (part, loaded) =>
    loader.load(urlOf(part), () => {
      loaded();
      drawSoon();
    }),
  );

  const onLost = () => lost(true);
  const onRestored = () => {
    lost(false);
    drawSoon();
  };
  canvas.addEventListener("webglcontextlost", onLost);
  canvas.addEventListener("webglcontextrestored", onRestored);

  return {
    stage,
    camera,
    drawSoon,
    resize(width, height) {
      if (width <= 0 || height <= 0) return;
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      drawing.setPixelRatio(Math.min(window.devicePixelRatio, 2));
      drawing.setSize(width, height, false);
      // At once: a canvas is empty when its size changes, so waiting for the next frame would flicker.
      draw();
    },
    dispose() {
      over = true;
      if (frame !== null) cancelAnimationFrame(frame);
      canvas.removeEventListener("webglcontextlost", onLost);
      canvas.removeEventListener("webglcontextrestored", onRestored);
      stage.dispose();
      // A browser keeps only so many drawings, and would hold this one until the canvas is cleaned up.
      drawing.forceContextLoss();
      drawing.dispose();
    },
  };
}

export type Stage = {
  show: StageScene["show"];
  aim: (camera: StagingCamera) => void;
  resize: Drawing["resize"];
  dispose: Drawing["dispose"];
};

/** The parts on a canvas as a shot's camera sees them; null where the browser can't. What it's given is as in drawOn. */
export function openStage(
  canvas: HTMLCanvasElement,
  parts: StageParts,
  urlOf: (part: WallPicture) => string,
  lost: (lost: boolean) => void,
  renderer?: (canvas: HTMLCanvasElement) => StageRenderer | null,
): Stage | null {
  const drawing = drawOn(canvas, parts, urlOf, lost, renderer);
  if (!drawing) return null;
  const { stage, camera, drawSoon, resize, dispose } = drawing;
  camera.near = 0.01;
  return {
    show(people, props) {
      stage.show(people, props);
      drawSoon();
    },
    aim(to) {
      // As far as the room's farthest corner, wherever the camera is: one can be left outside by a set made smaller.
      camera.far = Math.hypot(...to.position.map((at, axis) => Math.max(Math.abs(at), Math.abs(parts.room.size[axis] - at)))) + 1;
      aim(camera, to);
      drawSoon();
    },
    resize,
    dispose,
  };
}

/** three's renderer, or null for a browser without WebGL, or that won't give another drawing. */
function webgl(canvas: HTMLCanvasElement): StageRenderer | null {
  try {
    // Asked for here rather than by three, which writes an error to the console when there's none.
    const context = canvas.getContext("webgl2", { antialias: true });
    if (!context) return null;
    const renderer = new WebGLRenderer({ canvas, context });
    renderer.outputColorSpace = LinearSRGBColorSpace;
    return renderer;
  } catch {
    return null;
  }
}

/** A colour as CSS writes it, as its own numbers. */
export function plain(colour: string): Color {
  return new Color().setStyle(colour, LinearSRGBColorSpace);
}

function grey(brightness: number): Color {
  return new Color().setRGB(brightness, brightness, brightness, LinearSRGBColorSpace);
}

/** A turn clockwise seen from above, in degrees, as three has it. */
function turned(degrees: number): number {
  return (-degrees * Math.PI) / 180;
}

/**
 * How much nearer its wall each picture is hung than the server has it, where pictures overlap. They're all in one plane
 * there, and the server draws the first of them over the others.
 */
function stacked(pictures: WallPicture[]): Map<WallPicture, number> {
  const behind = new Map<WallPicture, number>();
  for (const [place, picture] of pictures.entries()) {
    const over = pictures.slice(0, place).filter((other) => overlap(picture, other)).map((other) => behind.get(other)! + UNDER);
    behind.set(picture, Math.min(Math.max(0, ...over), MOST_UNDER));
  }
  return behind;
}

/** Whether two pictures lie over each other on one wall. */
function overlap(one: WallPicture, other: WallPicture): boolean {
  if (one.inward.some((each, axis) => each !== other.inward[axis])) return false;
  const apart = one.center.map((each, axis) => each - other.center[axis]);
  const across = Math.abs(apart.reduce((sum, each, axis) => sum + each * one.across[axis], 0));
  return across < (one.size[0] + other.size[0]) / 2 && Math.abs(apart[2]) < (one.size[1] + other.size[1]) / 2;
}

/** Has a picture show only a piece of its image: left, top, width and height, as fractions from its top left. */
function crop(picture: PlaneGeometry, [left, top, width, height]: WallPicture["crop"]): void {
  const spots = picture.getAttribute("uv");
  for (let index = 0; index < spots.count; index++) {
    // An image's v runs up from its bottom.
    const [u, v] = [spots.getX(index), spots.getY(index)];
    spots.setXY(index, left + u * width, 1 - top - (1 - v) * height);
  }
}

/** A limb's shape, at three's origin. */
function limb(part: BodyPart): BufferGeometry {
  if (part.kind === "ellipsoid") return new SphereGeometry(1, SIDES, SIDES / 2);
  const length = new Vector3(...part.start).distanceTo(new Vector3(...part.end));
  return new CapsuleGeometry(part.radius, length, SIDES / 4, SIDES);
}

/** A limb's shape where it is on its body. */
function inPlace(mesh: Mesh, part: BodyPart): Mesh {
  if (part.kind === "ellipsoid") {
    mesh.position.set(...part.center);
    mesh.scale.set(...part.radii);
    return mesh;
  }
  const [start, end] = [new Vector3(...part.start), new Vector3(...part.end)];
  mesh.position.addVectors(start, end).multiplyScalar(0.5);
  // three's capsules stand along y.
  mesh.quaternion.setFromUnitVectors(ALONG_Y, end.sub(start).normalize());
  return mesh;
}
