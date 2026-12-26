package P_Return_Mutable_Reference with SPARK_Mode is
   type Node;
   type List_Access is access Node;
   type Node is record
      Value : aliased Integer;
      Next  : List_Access;
   end record;

   function Length (Head : access constant Node) return Natural is
     (if Head = null then 0 else Length (Head.Next) + 1)
     with Subprogram_Variant => (Structural => Head),
          Post => Length'Result <= 4_096;

   function Element
     (Head : access constant Node; Position : Positive) return Integer is
     (if Position = 1 then Head.Value else Element (Head.Next, Position - 1))
     with Pre => Head /= null and then Position <= Length (Head),
          Subprogram_Variant => (Structural => Head);

   function Mutable_Element
     (Head : access Node; Position : Positive) return access Integer
     with Pre => Head /= null and then Position <= Length (Head), -- SPARK-RMR-1 / RMR-1
          Post => Mutable_Element'Result.all = Element (Head, Position); -- SPARK-RMR-2 / RMR-2
   -- SPARK-RMR-3 / RMR-3 requires a final-value relation after the returned
   -- borrow ends; this probe intentionally uses no verifier-specific intrinsic.
   -- SPARK-RMR-4 / RMR-4 is the structural recursive traversal.
end P_Return_Mutable_Reference;
