### Project Overview
This `example` is a small project that checks the installed `areg` package: it compiles, links with
`areg::areg` and prints the default location of the `areg.init` configuration file.

> **Note:** Areg requires C++17 or newer. Linking `areg::areg` sets it.

---

### Build and Run Instructions

#### **Step 1: Copy the Example**

Copy the `example` directory to any location and open a terminal in it.

#### **Step 2: Configure the Project**

```bash
cmake -B ./build
```

If Areg is installed under a custom prefix (`cmake --install ... --prefix <prefix>`), pass it:

```bash
cmake -B ./build -DCMAKE_PREFIX_PATH=<prefix>
```

#### **Step 3: Compile and Run**

```bash
cmake --build ./build
```

Run the `example` binary in `./build` (with a multi-configuration generator such as Visual Studio,
in `./build/Debug` or `./build/Release`). `aregDeployRuntime(example)` copies the Areg shared
libraries (on Windows `areg.dll`, Debug `aregd.dll`) and `config/areg.init` beside it after each build.
