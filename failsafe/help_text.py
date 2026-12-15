# SPDX-License-Identifier: GPL-3.0-or-later
"""One plain-English "why it matters" line per check.

Shown in the panel only when the user turns on "Explain" (off by default, so the
normal problem view stays uncluttered). This is the rationale — what the check
means and why you'd care — which is different from a finding's message (what is
wrong right now) and its Tip (how to fix it).

Wording is deliberately hedged ("can", "may"): most of these conditions are
*risks*, not guaranteed failures, and some are legitimate in certain workflows.
Overstating them would undermine the tool's trust story.
"""

HELP = {
    1: ("Physics uses an object's transforms and mesh. Unapplied scale — and "
        "some rotation setups — can make a simulation behave unexpectedly, so "
        "it's worth applying them before baking."),
    2: ("Mass sets how a rigid body responds to forces and collisions. A value "
        "far off for its size can make it behave oddly — drifting, or pushing "
        "hard into other objects."),
    3: ("Rigid bodies that already overlap on the first frame can suddenly push "
        "apart or jitter as the simulation starts."),
    4: ("A Convex Hull shape approximates the outside of an object and can't "
        "represent hollow or concave regions. A Mesh or compound shape may suit "
        "the body's role better."),
    5: ("Collision surfaces that are very dense, or have internal/overlapping "
        "faces, can make a simulation slow or unstable."),
    6: ("A rigid body is only simulated if a Rigid Body World exists, is "
        "enabled, and contains it. (You can still move objects with animation "
        "instead.)"),
    7: ("Cloth and soft bodies only collide with objects that have a Collision "
        "modifier. Without one, they can fall straight through."),
    8: ("Negative or parent-inherited scale can invert normals and distort an "
        "object's collision size, so physics may behave unexpectedly."),
    9: ("Blender's physics has scale-dependent tolerances. Very tiny or very "
        "large objects can simulate less stably than roughly human-scale ones."),
    10: ("For mesh-based rigid-body shapes, Blender uses the object origin as "
         "the centre of mass. An offset origin can change how the body rotates; "
         "primitive shapes behave differently."),
    11: ("Collision margin adds a small tolerance that helps stability. Some "
         "shapes embed it, but if it's too large others can show a visible gap."),
    12: ("An animated passive collider usually needs the 'Animated' option, or "
         "its collision shape may stay frozen at the start frame."),
    13: ("A rigid-body constraint (a hinge or chain link) needs two properly "
         "set-up bodies, or it holds nothing together."),
    14: ("On a collider, the Collision modifier should sit below any deforming "
         "modifiers, or cloth may collide with the undeformed shape."),
    15: ("A cloth pin group holds the chosen vertices in place. If pinning is "
         "intended but the group is empty or missing, the whole cloth can drop."),
    16: ("A fluid domain only fills from a Flow or Inflow source inside it. If "
         "you expect fluid but see none, check the source."),
    17: ("An unbaked simulation is recomputed at render time, so it can differ "
         "from the viewport — or stall a render farm. Some workflows recalculate "
         "on purpose."),
    18: ("Blender can still report 'baked' after the cache files are gone. "
         "Disk-backed caches need their files present; in-memory and packed "
         "bakes are the exceptions."),
    19: ("If the bake stops before the last rendered frame, the simulation can "
         "freeze or look wrong past that point."),
    20: ("A missing required cache frame can cause a freeze or jump at that "
         "point in the render."),
    21: ("Two simulations pointing at the same cache location can overwrite each "
         "other's frames, unless their cache names differ."),
    22: ("A cache saved outside the project may not be found on another machine "
         "or a render farm, unless the path is still reachable there."),
    23: ("A baked sim plays over a fixed number of frames; change the scene frame "
         "rate afterward and the same cache now covers a different length of "
         "time, so the motion speeds up or slows down. Blender keeps no record of "
         "the frame rate a cache was baked at, so Failsafe watches a value you "
         "save instead: click Save Baseline right after a good bake, and later "
         "scans flag if the frame rate (or Rigid Body World time scale) changed "
         "since. A match means 'unchanged since the baseline' — not proof the "
         "cache was baked at that rate."),
    24: ("A cache inside a cloud-synced folder (Dropbox, Google Drive, OneDrive, "
         "iCloud and the like) can be locked, only partly uploaded, or replaced "
         "with an offline placeholder while a render reads it — any of which can "
         "corrupt frames. Keep caches in a plain local project folder for a bake "
         "or farm job."),
    25: ("When you rename or delete a simulated object, its old cache files can "
         "stay behind in the blendcache folder, quietly taking up disk space. "
         "They're harmless but wasteful; it's safe to remove ones no simulation "
         "owns once you're sure no other .blend shares the folder."),
    26: ("Changing a simulation's settings after you bake can make the existing "
         "cache no longer match what you'd get now. This compares your current "
         "settings against a baseline you chose to save (an external file, never "
         "written into your .blend). It can only tell you settings changed since "
         "that baseline was saved — not since the bake — so save the baseline "
         "right after baking for it to mean the most."),
    27: ("This fingerprints every baked cache frame (a SHA-256 of the file) when "
         "you click 'Save Cache Hash Baseline', then re-checks the files later "
         "(click 'Verify Cache Hashes') to tell you whether any changed. A match "
         "means the bytes are unchanged since the baseline — not that the cache is "
         "correct or will render. A mismatch means the file changed, which is "
         "exactly what a deliberate re-bake does, so it flags a change without "
         "calling it damage. It reads every cache byte, so it runs only when you "
         "ask (both buttons are separate from the quick Scan). Covers point caches "
         "(Cloth/Soft Body/Particles), Fluid (each Mantaflow stage — data, noise, "
         "mesh, particles, guiding, config — on its own), and Geometry Nodes disk "
         "bakes (packed GN bakes have no files, so they stay 'Couldn't verify')."),
    28: ("Textures, UDIM tiles, OpenVDB volumes, movie clips, sounds and fonts live "
         "in separate files. If one is missing, Blender still renders, but a missing texture "
         "shows up as solid magenta, which is easy to miss until a frame is "
         "reviewed. A missing OpenVDB volume file (or one frame of a volume "
         "sequence) renders as no smoke at all, with no message. Packed files are "
         "inside the .blend and are fine."),
    29: ("A scene is rendered through its scene camera. Without one Blender stops "
         "with \"Cannot render, no camera\", even if camera objects exist. "
         "Timeline markers bound to cameras also count."),
    30: ("Blender creates a missing output folder for you, but it can't save "
         "frames under a file, into a read-only folder, or onto a drive that "
         "isn't there. Those renders run and then save nothing."),
    31: ("Frames already at the output path are either replaced (Overwrite on) "
         "or skipped (Overwrite off). Skipping can leave a sequence that mixes an "
         "old render with the new one."),
    32: ("Linked .blend libraries are separate files. If one moves or is "
         "deleted, the data linked from it is replaced by empty placeholders and "
         "silently drops out of the render."),
    33: ("The viewport and the render are controlled separately. An object can be "
         "visible while you work but switched off for render, or hidden while you "
         "work but still render. Modifiers can be on in one and off in the other. "
         "Helpers like collision proxies are expected to differ and aren't flagged."),
    34: ("Absolute file paths point at one machine's folders. If the project moves, "
         "or renders on a farm that doesn't mount the same paths, those files go "
         "missing. Relative paths travel with the .blend. Packed files are inside it."),
    35: ("Compositor File Output nodes write extra images such as passes and "
         "mattes. They can fail without stopping the render. A path through a "
         "file, nothing connected, or Compositing turned off means the files never "
         "appear."),
    36: ("A long render can fill a disk partway through. This compares free space "
         "with an upper-bound estimate of the frames (uncompressed). Real files are "
         "usually smaller, so it warns rather than blocks."),
    37: ("Some output settings quietly change the delivered frames: a render "
         "region, a resolution below 100%, Simplify, a Cycles time limit, a "
         "transparent film in a format without alpha, or the Video Sequencer "
         "replacing the 3D render. A long render straight to a movie file can't be "
         "resumed after a crash. It also warns when the compositor runs on the GPU, "
         "and when Cycles is set to the GPU but this machine has no GPU device "
         "enabled, so the render would silently run on the CPU."),
    38: ("A simulation is baked against the geometry it receives. If a modifier "
         "before it, such as Subdivision, gives different geometry in the render, "
         "the bake no longer fits and Blender silently ignores it, so the object "
         "renders unsimulated. Flow emitters also render as solid meshes unless "
         "hidden from render."),
    39: ("Nodes added by an add-on need that add-on installed. Without it, what "
         "happens depends on the Blender version and the kind of node: a material, the compositor or a "
         "Geometry Nodes object may silently render differently, or render as "
         "made. Failsafe fails it where this Blender version is proven to change "
         "the render, warns where it's proven not to, and says it couldn't verify "
         "on a version or kind of node it hasn't measured."),
    40: ("A material renders black if nothing is connected to the Material Output "
         "the engine uses (an output set to this engine wins over one set to All). "
         "A world with nothing connected to its World Output renders a black "
         "background and lights nothing; a light whose nodes have nothing "
         "connected to the Light Output is off in Cycles. "
         "A red (invalid) link is ignored when rendering. Faces on an empty "
         "material slot get Blender's default grey. An image used as data "
         "(roughness, strength, normals) but set to a colour colour space is "
         "decoded as colour, so its values change. An image whose colour space "
         "isn't in this Blender's colour configuration (a file made with another "
         "OCIO config) is decoded with the default space. Failsafe checks every material "
         "that renders."),
    41: ("The textures and geometry a render uses must fit in memory. Failsafe adds up "
         "a lower bound (each image at its stored size, plus base mesh geometry) and "
         "warns when even that is more than this machine's RAM. A real render needs "
         "more. GPU memory isn't read, so a large scene rendered on the GPU is "
         "reported as couldn't verify."),
    42: ("A Subdivision Surface or Multires modifier can render far more geometry than "
         "the viewport shows when its Render level is higher. Failsafe counts the "
         "faces at render level exactly and warns when they are many times the "
         "viewport's. It also sums up the workload (frames, resolution, samples). "
         "Render time depends on the hardware, so it isn't estimated from settings: "
         "the test render times a real frame."),
}
