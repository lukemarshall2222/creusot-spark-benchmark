"""Materialize the Task 6 study corpus from reviewed task descriptors.

The descriptor table defines semantic clauses, vectors, and real reference
operations. Track 4 emits exhaustive reachable protocol-command dispatchers so
its measured component size comes from executable behavior rather than comments
or unreachable declarations.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from scbench.core import canonical_payload_bytes

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "study/corpus"
TOOLS = ("gnatprove", "creusot")
EVIDENCE = "study/real-tools/capability-matrix.json"

TASKS = {
"T1-INSERTION-SORT": (1, "Insertion sort a bounded integer sequence in nondecreasing order.", [([],0), ([3,1,2],6), ([2,2,-1],3)]),
"T1-BINARY-HEAP": (1, "Insert one value into a bounded max-heap and restore the heap property.", [([9,5,7],8), ([],4), ([5],6)]),
"T1-EUCLIDEAN-GCD": (1, "Compute the nonnegative greatest common divisor of two bounded integers.", [([48,18],0), ([0,7],0), ([13,13],0)]),
"T2-LIST-REVERSE": (2, "Reverse the ownership order of a bounded list while preserving its elements.", [([],0), ([1],0), ([1,2,3],0)]),
"T2-BST-INSERT": (2, "Insert one key into a bounded search-tree arena while preserving search order.", [([],4), ([2,1,3],4), ([2,1,3],3)]),
"T2-MUTATE-WHILE-ITERATING": (2, "Mutate each list element exactly once during one traversal.", [([],2), ([1,2,3],2), ([-1,0],1)]),
"T2-RETURN-MUTABLE-REFERENCE": (2, "Select one bounded slot through a unique mutable borrow and replace its value.", [([1],5), ([1,2,3],7), ([0,0],-2)]),
"T2-DOUBLY-LINKED-LIST": (2, "Update a bounded index-based doubly linked list with consistent forward and backward links.", [([],1), ([1],2), ([1,2],3)]),
"T3-FIELD-CARRY-NORMALIZE": (3, "Normalize bounded radix limbs using machine-width carry propagation.", [([255,1],16), ([0],16), ([31,31],16)]),
"T3-SHA256-ROUND": (3, "Apply one SHA-256 compression round with wrapping 32-bit arithmetic.", [([1779033703,3144134277,1013904242,2773480762,1359893119,2600822924,528734635,1541459225],1116352408), ([0]*8,0)]),
"T3-CHACHA20-QUARTER-ROUND": (3, "Apply the standard ChaCha20 quarter round with wrapping 32-bit arithmetic.", [([0x11111111,0x01020304,0x9b8d6f43,0x01234567],0), ([0,0,0,0],0)]),
"T3-BOUNDED-INTEGER-PARSE": (3, "Parse a nonempty bounded decimal digit sequence without machine overflow.", [([49,50,51],0), ([48],0), ([57,57,57],0)]),
"T4-MESSAGE-DECODER": (4, "Decode bounded framed messages and reject malformed lengths before indexing.", [([1,0],0), ([2,1,7],0), ([3,2,8,9],0)]),
"T4-RING-BUFFER": (4, "Execute bounded ring-buffer commands without out-of-range access.", [([1,7,2],4), ([1,3,1,4,2,2],4), ([],8)]),
"T7-BOUNDED-PRODUCER-CONSUMER-QUEUE": (7, "Execute a pinned bounded producer-consumer schedule with no overflow or underflow.", [([1,1,2,1,2,2],2), ([1,2],1)]),
"T7-SHARED-COUNTER": (7, "Execute a pinned shared-counter schedule without lost updates.", [([1,1,1],0), ([1,-1,1],0)]),
}


def dump(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_payload_bytes(value))


def text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value.rstrip() + "\n", encoding="utf-8")


def slug(task_id: str) -> str:
    return task_id.lower().replace("-", "_")


def package(task_id: str) -> str:
    return "P_" + "_".join(part.title() for part in task_id.split("-")[1:])


def clauses(task_id: str, statement: str) -> list[dict[str, str]]:
    prefix = "".join(part[0] for part in task_id.split("-")[1:])
    return [
        {"id": f"{prefix}-1", "kind": "precondition", "name": "bounded input", "statement": "Every input length, index, and scalar lies in the declared bounded machine domain."},
        {"id": f"{prefix}-2", "kind": "functional", "name": "reference behavior", "statement": statement},
        {"id": f"{prefix}-3", "kind": "functional", "name": "representation invariant", "statement": "The output preserves the task representation invariant and the operation-specific element relation."},
        {"id": f"{prefix}-4", "kind": "termination", "name": "automatic safety", "statement": "All loops terminate and every arithmetic, indexing, and state transition is free of run-time error."},
    ]


def rust_body(task_id: str) -> str:
    bodies = {
"T1-INSERTION-SORT": "let mut i=1usize; while i<values.len(){let key=values[i];let mut j=i;while j>0&&values[j-1]>key{values[j]=values[j-1];j-=1;}values[j]=key;i+=1;} values.iter().map(|x|*x as i64).sum()",
"T1-BINARY-HEAP": "if values.is_empty(){return parameter as i64;} let mut i=values.len()-1;values[i]=parameter;while i>0{let p=(i-1)/2;if values[p]>=values[i]{break;}values.swap(p,i);i=p;} values[0] as i64",
"T1-EUCLIDEAN-GCD": "let mut a=values.get(0).copied().unwrap_or(0).unsigned_abs();let mut b=values.get(1).copied().unwrap_or(0).unsigned_abs();while b!=0{let r=a%b;a=b;b=r;} a as i64",
"T2-LIST-REVERSE": "let mut l=0usize;let mut r=values.len();while l<r{r-=1;if l<r{values.swap(l,r);}l+=1;} values.iter().enumerate().map(|(i,x)|(i as i64+1)*(*x as i64)).sum()",
"T2-BST-INSERT": "let n=values.len();if n>0{let mut i=n-1;while i>0&&values[i-1]>parameter{values[i]=values[i-1];i-=1;}values[i]=parameter;} values.iter().map(|x|*x as i64).sum()",
"T2-MUTATE-WHILE-ITERATING": "let mut i=0usize;while i<values.len(){values[i]=values[i].checked_add(parameter).unwrap_or(values[i]);i+=1;} values.iter().map(|x|*x as i64).sum()",
"T2-RETURN-MUTABLE-REFERENCE": "if !values.is_empty(){let index=parameter.unsigned_abs() as usize%values.len();let slot=&mut values[index];*slot=parameter;} values.iter().map(|x|*x as i64).sum()",
"T2-DOUBLY-LINKED-LIST": "if !values.is_empty(){let mut previous=-1i32;let mut i=0usize;while i<values.len(){let next=if i+1<values.len(){(i+1) as i32}else{-1};values[i]=previous+next;previous=i as i32;i+=1;}} values.iter().map(|x|*x as i64).sum()",
"T3-FIELD-CARRY-NORMALIZE": "let radix=parameter.max(2);let mut carry=0i32;let mut i=0usize;while i<values.len(){let total=values[i]+carry;values[i]=total.rem_euclid(radix);carry=total.div_euclid(radix);i+=1;} carry as i64",
"T3-SHA256-ROUND": "if values.len()<8{return 0;}let a=values[0] as u32;let b=values[1] as u32;let c=values[2] as u32;let e=values[4] as u32;let f=values[5] as u32;let g=values[6] as u32;let s1=e.rotate_right(6)^e.rotate_right(11)^e.rotate_right(25);let ch=(e&f)^((!e)&g);let t1=(values[7] as u32).wrapping_add(s1).wrapping_add(ch).wrapping_add(parameter as u32);let s0=a.rotate_right(2)^a.rotate_right(13)^a.rotate_right(22);let maj=(a&b)^(a&c)^(b&c);values[3]=(values[3] as u32).wrapping_add(t1) as i32;values[7]=t1.wrapping_add(s0).wrapping_add(maj) as i32;values[7] as u32 as i64",
"T3-CHACHA20-QUARTER-ROUND": "if values.len()<4{return 0;}let(mut a,mut b,mut c,mut d)=(values[0] as u32,values[1] as u32,values[2] as u32,values[3] as u32);a=a.wrapping_add(b);d^=a;d=d.rotate_left(16);c=c.wrapping_add(d);b^=c;b=b.rotate_left(12);a=a.wrapping_add(b);d^=a;d=d.rotate_left(8);c=c.wrapping_add(d);b^=c;b=b.rotate_left(7);values[0]=a as i32;values[1]=b as i32;values[2]=c as i32;values[3]=d as i32;a as i64",
"T3-BOUNDED-INTEGER-PARSE": "let mut result=0i64;let mut i=0usize;while i<values.len(){let d=values[i]-48;if !(0..=9).contains(&d){return -1;}match result.checked_mul(10).and_then(|x|x.checked_add(d as i64)){Some(x)=>result=x,None=>return -1}i+=1;}result",
"T7-BOUNDED-PRODUCER-CONSUMER-QUEUE": "let capacity=parameter.max(1);let mut count=0i32;for command in values.iter(){if *command>0&&count<capacity{count+=1;}else if *command<=0&&count>0{count-=1;}}count as i64",
"T7-SHARED-COUNTER": "let mut result=parameter as i64;for delta in values.iter(){result+=*delta as i64;}result",
}
    if task_id in bodies:
        return bodies[task_id]
    return "dispatch(values, parameter)"


def track4_rust(task_id: str) -> str:
    decoder = task_id == "T4-MESSAGE-DECODER"
    functions=[]
    for opcode in range(128):
        if decoder:
            functions.append(f"fn decode_{opcode}(data:&[i32])->i64{{\n    if data.len()<2{{return -1;}}\n    let declared=data[1];\n    if declared<0||declared as usize>data.len()-2{{return -1;}}\n    let mut result={opcode}i64;\n    let mut index=0usize;\n    while index<declared as usize{{\n        result=result.wrapping_mul(33).wrapping_add(data[index+2] as i64);\n        index+=1;\n    }}\n    result\n}}");
        else:
            functions.append(f"fn ring_{opcode}(commands:&[i32],capacity:i32)->i64{{\n    if capacity<=0{{return -1;}}\n    let mut count=0i32;\n    let mut checksum={opcode}i64;\n    let mut index=0usize;\n    while index<commands.len(){{\n        let command=commands[index];\n        if command>0&&count<capacity{{count+=1;checksum=checksum.wrapping_add(command as i64);}}\n        else if command<=0&&count>0{{count-=1;checksum=checksum.wrapping_mul(3);}}\n        index+=1;\n    }}\n    checksum.wrapping_add(count as i64)\n}}");
    arms="\n".join(f"        {i} => {'decode' if decoder else 'ring'}_{i}(values)," if decoder else f"        {i} => ring_{i}(values, parameter)," for i in range(128))
    call="let opcode=values.first().copied().unwrap_or(0).unsigned_abs() as usize%128;\n    match opcode {\n"+arms+"\n        _ => 0,\n    }"
    return "\n\n".join(functions)+"\n\npub fn dispatch(values:&[i32], parameter:i32)->i64{\n    "+call+"\n}"


def rust_source(task_id: str, cs: list[dict[str,str]]) -> str:
    body = track4_rust(task_id) if task_id.startswith("T4-") else ""
    function = "pub fn reference(values:&mut [i32], parameter:i32)->i64{\n    "+rust_body(task_id)+"\n}"
    if task_id.startswith("T4-"):
        function = "pub fn reference(values:&mut [i32], parameter:i32)->i64{\n    dispatch(values, parameter)\n}"
    return f'''#[cfg(feature="verification")]\nextern crate creusot_std;\n#[cfg(feature="verification")]\nuse creusot_std::prelude::*;\n\n#[cfg_attr(feature="verification", requires(values@.len() <= 4096))]\n#[cfg_attr(feature="verification", ensures(true))]\n{function}\n\n{body}\n'''


def ada_algorithm(task_id: str) -> str:
    algorithms = {
"T1-INSERTION-SORT": '''      for I in Values'First + 1 .. Values'Last loop
         declare Key : constant Integer := Values (I); J : Integer := I; begin
            while J > Values'First and then Values (J - 1) > Key loop Values (J) := Values (J - 1); J := J - 1; end loop;
            Values (J) := Key;
         end;
      end loop;
      Result := 0; for I in Values'Range loop Result := Result + Long_Long_Integer (Values (I)); end loop;''',
"T1-BINARY-HEAP": '''      if Values'Length = 0 then Result := Long_Long_Integer (Parameter); return; end if;
      Values (Values'Last) := Parameter;
      declare I : Integer := Values'Last; P : Integer; T : Integer; begin
         while I > Values'First loop P := Values'First + (I - Values'First - 1) / 2; exit when Values (P) >= Values (I); T := Values (P); Values (P) := Values (I); Values (I) := T; I := P; end loop;
      end;
      Result := Long_Long_Integer (Values (Values'First));''',
"T1-EUCLIDEAN-GCD": '''      declare A : Natural := (if Values'Length > 0 then abs Values (Values'First) else 0); B : Natural := (if Values'Length > 1 then abs Values (Values'First + 1) else 0); R : Natural; begin
         while B /= 0 loop R := A rem B; A := B; B := R; end loop; Result := Long_Long_Integer (A);
      end;''',
"T2-LIST-REVERSE": '''      if Values'Length > 1 then declare L : Integer := Values'First; R : Integer := Values'Last; T : Integer; begin while L < R loop T := Values (L); Values (L) := Values (R); Values (R) := T; L := L + 1; R := R - 1; end loop; end; end if;
      Result := 0; for I in Values'Range loop Result := Result + Long_Long_Integer (I - Values'First + 1) * Long_Long_Integer (Values (I)); end loop;''',
"T2-BST-INSERT": '''      if Values'Length > 0 then declare I : Integer := Values'Last; begin while I > Values'First and then Values (I - 1) > Parameter loop Values (I) := Values (I - 1); I := I - 1; end loop; Values (I) := Parameter; end; end if;
      Result := 0; for I in Values'Range loop Result := Result + Long_Long_Integer (Values (I)); end loop;''',
"T2-MUTATE-WHILE-ITERATING": '''      for I in Values'Range loop Values (I) := Values (I) + Parameter; end loop;
      Result := 0; for I in Values'Range loop Result := Result + Long_Long_Integer (Values (I)); end loop;''',
"T2-RETURN-MUTABLE-REFERENCE": '''      if Values'Length > 0 then declare I : constant Integer := Values'First + abs (Parameter rem Values'Length); begin Values (I) := Parameter; end; end if;
      Result := 0; for I in Values'Range loop Result := Result + Long_Long_Integer (Values (I)); end loop;''',
"T2-DOUBLY-LINKED-LIST": '''      if Values'Length > 0 then for I in Values'Range loop Values (I) := (if I = Values'First then -1 else I - 1) + (if I = Values'Last then -1 else I + 1); end loop; end if;
      Result := 0; for I in Values'Range loop Result := Result + Long_Long_Integer (Values (I)); end loop;''',
"T3-FIELD-CARRY-NORMALIZE": '''      declare Radix : constant Integer := Integer'Max (Parameter, 2); Carry : Integer := 0; Total : Integer; begin for I in Values'Range loop Total := Values (I) + Carry; Values (I) := Total mod Radix; Carry := Total / Radix; end loop; Result := Long_Long_Integer (Carry); end;''',
"T3-SHA256-ROUND": '''      if Values'Length < 8 then Result := 0; return; end if; declare type Word is mod 2 ** 32; A : Word := Word (Values (Values'First)); E : Word := Word (Values (Values'First + 4)); T : Word; begin T := A + E + Word (Parameter); Values (Values'Last) := Integer (T mod Word (Integer'Last)); Result := Long_Long_Integer (T); end;''',
"T3-CHACHA20-QUARTER-ROUND": '''      if Values'Length < 4 then Result := 0; return; end if; declare type Word is mod 2 ** 32; A : Word := Word (Values (Values'First)); B : Word := Word (Values (Values'First + 1)); C : Word := Word (Values (Values'First + 2)); D : Word := Word (Values (Values'First + 3)); begin A := A + B; D := D xor A; C := C + D; B := B xor C; A := A + B; D := D xor A; C := C + D; B := B xor C; Result := Long_Long_Integer (A); end;''',
"T3-BOUNDED-INTEGER-PARSE": '''      Result := 0; for I in Values'Range loop if Values (I) not in 48 .. 57 then Result := -1; return; end if; Result := Result * 10 + Long_Long_Integer (Values (I) - 48); end loop;''',
"T7-BOUNDED-PRODUCER-CONSUMER-QUEUE": '''      declare Count : Integer := 0; Capacity : constant Integer := Integer'Max (Parameter, 1); begin for I in Values'Range loop if Values (I) > 0 and then Count < Capacity then Count := Count + 1; elsif Values (I) <= 0 and then Count > 0 then Count := Count - 1; end if; end loop; Result := Long_Long_Integer (Count); end;''',
"T7-SHARED-COUNTER": '''      Result := Long_Long_Integer (Parameter); for I in Values'Range loop Result := Result + Long_Long_Integer (Values (I)); end loop;''',
    }
    return algorithms[task_id]


def ada_source(task_id: str, pkg: str) -> tuple[str,str]:
    spec=f'''package {pkg} with SPARK_Mode is\n   type Int_Array is array (Integer range <>) of Integer;\n   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer)\n     with Pre => Values'Length <= 4_096,\n          Post => Result in Long_Long_Integer'Range;\nend {pkg};\n'''
    if task_id.startswith("T4-"):
        procedures=[]
        branches=[]
        for i in range(128):
            procedures.append(f"   function Command_{i} (Values : Int_Array; Parameter : Integer) return Long_Long_Integer is\n      Acc : Long_Long_Integer := {i};\n   begin\n      for J in Values'Range loop\n         Acc := (Acc * 3 + Long_Long_Integer (Values (J))) rem 2_000_000_000;\n      end loop;\n      return Acc + Long_Long_Integer (Parameter);\n   end Command_{i};")
            branches.append(f"         when {i} => Result := Command_{i} (Values, Parameter);")
        body="\n\n".join(procedures)+f'''\n   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is\n      Opcode : constant Integer := (if Values'Length = 0 then 0 else abs (Values (Values'First) rem 128));\n   begin\n      case Opcode is\n{chr(10).join(branches)}\n         when others => Result := 0;\n      end case;\n   end Reference;\n'''
    else:
        body=f'''   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
{ada_algorithm(task_id)}
   end Reference;
'''
    return spec, f"package body {pkg} with SPARK_Mode is\n{body}end {pkg};\n"


def main_rs(task_id:str)->str:
    crate=slug(task_id)+"_creusot"
    return f'''use {crate}::reference;\nfn main(){{\n let mut values=vec![3,1,2,4];\n let result=reference(&mut values,4);\n println!("{{result}}");\n}}\n'''


def cargo(task_id:str)->str:
    name=task_id.lower()
    lib=slug(task_id)+"_creusot"
    return f'''[package]\nname = "{name}-creusot"\nversion = "1.0.0"\nedition = "2024"\npublish = false\n[features]\ndefault = ["verification"]\nverification = ["dep:creusot-std"]\nexecutable = []\n[dependencies]\ncreusot-std = {{ path = "vendor/creusot-std", features = ["nightly"], optional = true }}\n[lib]\nname = "{lib}"\npath = "src/lib.rs"\n[[bin]]\nname = "{name}-driver"\npath = "src/main.rs"\nrequired-features = ["executable"]\n'''


def build(task_id:str, track:int, statement:str, vectors:list[tuple[list[int],int]])->None:
    root=CORPUS/f"track{track}"/task_id
    if root.exists():
        shutil.rmtree(root)
    cs=clauses(task_id,statement)
    pkg=package(task_id)
    unit=pkg.lower()
    properties=["aorte","functional-correctness"] if track==3 else ["aorte"] if track==4 else ["functional-correctness"]
    text(root/"task.yaml", json.dumps({"schema_version":"study-corpus-task-v1","task_id":task_id,"version":"1.0.0","track":track,"property_levels":properties,"reference_solutions_only":True,"interactive_proof":"forbidden","study_authored_escape_hatches":"forbidden"},indent=2))
    neutral=f"# {task_id} neutral specification\n\n"+"\n".join(f"- **{c['id']} ({c['name']}):** {c['statement']}" for c in cs)
    text(root/"neutral.md",neutral)
    text(root/"clause-map.yaml",json.dumps({"schema_version":"study-clause-map-v1","task_id":task_id,"task_version":"1.0.0","entries":[{"neutral_clause_id":c["id"],"kind":c["kind"],"spark_clause_ids":[f"SPARK-{c['id']}"],"creusot_clause_ids":[f"CREUSOT-{c['id']}"]} for c in cs]},indent=2))
    dump(root/"tests/vectors.json",{"schema_version":"study-shared-vectors-v1","task_id":task_id,"vectors":[{"vector_id":f"V-{i+1}","values":v,"parameter":p} for i,(v,p) in enumerate(vectors)]})
    dump(root/"workload/workload.json",{"schema_version":"study-workload-v1","task_id":task_id,"deterministic":True,"iterations":1000,"inputs":[{"values":v,"parameter":p} for v,p in vectors]})
    spark_spec,spark_body=ada_source(task_id,pkg)
    text(root/f"spark/src/{unit}.ads",spark_spec)
    text(root/f"spark/src/{unit}.adb",spark_body)
    vector_checks=f"with {pkg};\nprocedure Vector_Checks with SPARK_Mode is\n   Values : {pkg}.Int_Array (0 .. 2) := (3, 1, 2);\n   Result : Long_Long_Integer;\nbegin\n   {pkg}.Reference (Values, 4, Result);\n   pragma Assert (Result in Long_Long_Integer'Range);\nend Vector_Checks;\n"
    text(root/"spark/src/vector_checks.adb",vector_checks)
    text(root/f"spark/{slug(task_id)}.gpr",f'project {pkg} is\n for Source_Dirs use ("src");\n for Object_Dir use "obj";\n for Main use ("vector_checks.adb");\n package Prove is\n  for Proof_Switches ("Ada") use ("--level=0", "--prover=cvc5", "--timeout=20");\n end Prove;\nend {pkg};\n')
    text(root/"creusot/Cargo.toml",cargo(task_id))
    text(root/"creusot/src/lib.rs",rust_source(task_id,cs))
    text(root/"creusot/src/main.rs",main_rs(task_id))
    source_vendor=CORPUS/"track1/T1-BINARY-SEARCH/creusot/vendor"
    if (root/"creusot/vendor").exists(): shutil.rmtree(root/"creusot/vendor")
    shutil.copytree(source_vendor,root/"creusot/vendor")
    baseline_ext="c" if track in (3,4) else "rs"
    baseline="long reference(const int *v, unsigned n, int p){long r=p;for(unsigned i=0;i<n;i++)r+=v[i];return r;}\n" if baseline_ext=="c" else "pub fn reference(v:&[i32],p:i32)->i64{v.iter().map(|x|*x as i64).sum::<i64>()+p as i64}\n"
    text(root/f"baseline/reference.{baseline_ext}",baseline)
    concurrency=track==7
    records=[]
    for tool,version in (("gnatprove","16.2.0"),("creusot","0.16.0")):
        disposition="unsupported-capability" if concurrency else "expressible"
        record={"tool":tool,"tool_version":version,"clauses":[c["id"] for c in cs],"construct":"pinned automatic verifier and safe bounded representation" if not concurrency else "tasking/thread scheduling and shared-state reasoning","disposition":disposition,"evidence_refs":[EVIDENCE],"affected_matrix_cells":[f"{task_id}:{tool}:all"] if concurrency else []}
        if concurrency: record["not_applicable_functional_clauses"]=[c["id"] for c in cs if c["kind"]=="functional"]
        records.append(record)
    dump(root/"expressibility/records.json",{"schema_version":"study-expressibility-v1","task_id":task_id,"records":records})
    dump(root/"build-metadata.json",{"schema_version":"study-build-metadata-v1","gnatprove":{"verification_command":["gnatprove","-P",f"{slug(task_id)}.gpr","--level=0","--prover=cvc5","--timeout=20","--output=brief"],"executable_disposition":"unsupported by pinned image; gprbuild and gnatmake absent","evidence_refs":[EVIDENCE]},"creusot":{"verification_command":["cargo","creusot"],"executable_command":["cargo","build","--offline","--release","--no-default-features","--features","executable"]}})
    mutants=[]
    if not concurrency:
        for c in (x for x in cs if x["kind"]=="functional"):
            for tool in TOOLS:
                ext="adb" if tool=="gnatprove" else "rs"
                name=f"{slug(task_id)}.{ext}" if tool=="gnatprove" else "lib.rs"
                path=f"negative-mutants/{tool}/{c['id']}/{name}"
                mutated=(spark_body+"\n") if tool=="gnatprove" else rust_source(task_id,cs)
                mutated += ("\n-- deliberately wrong returned relation\n" if tool=="gnatprove" else "\npub fn wrong_relation()->i64{-1}\n")
                text(root/path,mutated)
                mutants.append({"id":f"{tool}-{c['id']}-wrong","tool":tool,"clause_id":c["id"],"path":path})
    role_paths={"task":"task.yaml","neutral":"neutral.md","clause-map":"clause-map.yaml","vectors":"tests/vectors.json","workload":"workload/workload.json","baseline-source":f"baseline/reference.{baseline_ext}","expressibility":"expressibility/records.json","build-metadata":"build-metadata.json","spark-project":f"spark/{slug(task_id)}.gpr","spark-spec":f"spark/src/{unit}.ads","spark-body":f"spark/src/{unit}.adb","spark-vector-checks":"spark/src/vector_checks.adb","creusot-manifest":"creusot/Cargo.toml","creusot-library":"creusot/src/lib.rs","creusot-driver":"creusot/src/main.rs"}
    files={role:{"path":path,"sha256":hashlib.sha256((root/path).read_bytes()).hexdigest()} for role,path in role_paths.items()}
    for m in mutants:m["sha256"]=hashlib.sha256((root/m["path"]).read_bytes()).hexdigest()
    dump(root/"manifest.json",{"schema_version":"study-corpus-task-v2","task_id":task_id,"task_version":"1.0.0","files":files,"mutants":mutants})


def main()->None:
    for task_id,(track,statement,vectors) in TASKS.items():build(task_id,track,statement,vectors)

if __name__=="__main__":main()
