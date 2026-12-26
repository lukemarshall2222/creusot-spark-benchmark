package P_List_Reverse with SPARK_Mode is
   type Node;
   type List_Access is access Node;
   type Node is record
      Value : Integer;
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

   procedure Reverse_List (Head : in out List_Access)
     with Pre => Length (Head) <= 4_096, -- SPARK-LR-1 / LR-1
          Post => Length (Head) = Length (Head)'Old -- SPARK-LR-3 / LR-3
            and then
              (for all Position in 1 .. Length (Head) =>
                 Element (Head, Position) =
                   Element (Head'Old, Length (Head) - Position + 1)); -- SPARK-LR-2 / LR-2
   -- SPARK-LR-4 / LR-4 is the structural loop variant in the body.
end P_List_Reverse;
