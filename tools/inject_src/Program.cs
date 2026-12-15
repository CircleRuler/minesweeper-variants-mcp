using System;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

/// 注入策略（不合并类型，避免 IL 重写导致 InvalidProgramException）：
///   - 给 Startup 加静态字段 AIBridgePump : Action
///   - Startup._Ready / Menu._Ready 开头：Assembly.LoadFrom(bridge.dll) → Bridge.Boot()
///   - Startup._Process / Menu._Process / Player._Process 开头：if (Startup.AIBridgePump != null) Startup.AIBridgePump();
/// 桥接 DLL 放在游戏 exe 旁；加载路径运行时由 Godot.OS.GetExecutablePath() 推导，与工作目录无关。
class Program
{
    static void Main(string[] args)
    {
        if (args.Length != 3)
            throw new ArgumentException("usage: aiinject <original.dll> <bridge-filename> <output.dll>");
        if (Path.GetFileName(args[1]) != args[1] || string.IsNullOrWhiteSpace(args[1]))
            throw new ArgumentException("bridge must be a filename beside the game executable");
        var gamePath = args[0];
        var bridgeName = args[1];
        var outPath = args[2];

        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetDirectoryName(Path.GetFullPath(gamePath)));
        var game = AssemblyDefinition.ReadAssembly(gamePath, new ReaderParameters { AssemblyResolver = resolver });
        var gm = game.MainModule;
        var mscore = gm.AssemblyReferences.First(a => a.Name == "mscorlib");

        var actionType = new TypeReference("System", "Action", gm, mscore);
        var asmType = new TypeReference("System.Reflection", "Assembly", gm, mscore);
        var typeType = new TypeReference("System", "Type", gm, mscore);
        var miType = new TypeReference("System.Reflection", "MethodInfo", gm, mscore);
        var objType = gm.TypeSystem.Object;
        var strType = gm.TypeSystem.String;
        var voidType = gm.TypeSystem.Void;
        var boolType = gm.TypeSystem.Boolean;
        var objArr = new ArrayType(objType);
        var typeArr = new ArrayType(typeType);

        var loadFrom = new MethodReference("LoadFrom", asmType, asmType) { HasThis = false };
        loadFrom.Parameters.Add(new ParameterDefinition("assemblyFile", ParameterAttributes.None, strType));
        var getType = new MethodReference("GetType", typeType, asmType) { HasThis = true };
        getType.Parameters.Add(new ParameterDefinition("name", ParameterAttributes.None, strType));
        var getMethod2 = new MethodReference("GetMethod", miType, typeType) { HasThis = true };
        getMethod2.Parameters.Add(new ParameterDefinition("name", ParameterAttributes.None, strType));
        getMethod2.Parameters.Add(new ParameterDefinition("types", ParameterAttributes.None, typeArr));
        var invokeMi = new MethodReference("Invoke", objType, miType) { HasThis = true };
        invokeMi.Parameters.Add(new ParameterDefinition("obj", ParameterAttributes.None, objType));
        invokeMi.Parameters.Add(new ParameterDefinition("parameters", ParameterAttributes.None, objArr));
        var invokeAct = new MethodReference("Invoke", voidType, actionType) { HasThis = true };

        var godot = gm.AssemblyReferences.First(a => a.Name == "GodotSharp");
        var osType = new TypeReference("Godot", "OS", gm, godot);
        var pathType = new TypeReference("System.IO", "Path", gm, mscore);
        var getExecutable = new MethodReference("GetExecutablePath", strType, osType) { HasThis = false };
        var getDirectory = new MethodReference("GetDirectoryName", strType, pathType) { HasThis = false };
        getDirectory.Parameters.Add(new ParameterDefinition(strType));
        var combine = new MethodReference("Combine", strType, pathType) { HasThis = false };
        combine.Parameters.Add(new ParameterDefinition(strType));
        combine.Parameters.Add(new ParameterDefinition(strType));

        var startup = gm.Types.First(t => t.Name == "Startup");
        if (startup.Fields.Any(f => f.Name == "AIBridgePump"))
            throw new InvalidOperationException("assembly already injected; rebuild from the original DLL");
        var pumpField = new FieldDefinition("AIBridgePump",
            FieldAttributes.Public | FieldAttributes.Static, actionType);
        startup.Fields.Add(pumpField);

        int hooks = 0;
        foreach (var tn in new[] { "Startup", "Menu" })
        {
            var t = gm.Types.FirstOrDefault(x => x.Name == tn);
            var ready = t?.Methods.FirstOrDefault(x => x.Name == "_Ready");
            if (ready == null || !ready.HasBody) { Console.WriteLine("skip " + tn + "._Ready"); continue; }

            var il = ready.Body.GetILProcessor();
            var first = ready.Body.Instructions.First();
            void Emit(Instruction i) => il.InsertBefore(first, i);

            Emit(il.Create(OpCodes.Call, getExecutable));
            Emit(il.Create(OpCodes.Call, getDirectory));
            Emit(il.Create(OpCodes.Ldstr, bridgeName));
            Emit(il.Create(OpCodes.Call, combine));
            Emit(il.Create(OpCodes.Call, loadFrom));
            Emit(il.Create(OpCodes.Ldstr, "AIBridgeNS.Bridge"));
            Emit(il.Create(OpCodes.Callvirt, getType));
            Emit(il.Create(OpCodes.Ldstr, "Boot"));
            Emit(il.Create(OpCodes.Ldc_I4_0));
            Emit(il.Create(OpCodes.Newarr, typeType));
            Emit(il.Create(OpCodes.Callvirt, getMethod2));
            Emit(il.Create(OpCodes.Ldnull));
            Emit(il.Create(OpCodes.Ldnull));
            Emit(il.Create(OpCodes.Callvirt, invokeMi));
            Emit(il.Create(OpCodes.Pop));
            hooks++;
            Console.WriteLine("boot -> " + tn + "._Ready");
        }

        foreach (var tn in new[] { "Startup", "Menu", "Player" })
        {
            var t = gm.Types.FirstOrDefault(x => x.Name == tn);
            var proc = t?.Methods.FirstOrDefault(x => x.Name == "_Process");
            if (proc == null || !proc.HasBody) { Console.WriteLine("skip " + tn + "._Process"); continue; }

            var il = proc.Body.GetILProcessor();
            var first = proc.Body.Instructions.First();
            var done = il.Create(OpCodes.Nop);

            // ldsfld pump; brfalse done; ldsfld pump; callvirt Invoke; done:
            il.InsertBefore(first, il.Create(OpCodes.Ldsfld, pumpField));
            il.InsertBefore(first, il.Create(OpCodes.Brfalse_S, done));
            il.InsertBefore(first, il.Create(OpCodes.Ldsfld, pumpField));
            il.InsertBefore(first, il.Create(OpCodes.Callvirt, invokeAct));
            il.InsertBefore(first, done);
            hooks++;
            Console.WriteLine("pump -> " + tn + "._Process");
        }

        game.Write(outPath, new WriterParameters { WriteSymbols = false });
        Console.WriteLine("wrote " + outPath + " with " + hooks + " hooks");
    }
}
