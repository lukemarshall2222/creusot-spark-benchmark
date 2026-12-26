package P_Mutate_While_Iterating with SPARK_Mode is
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

   function Add_Is_Safe
     (Head : access constant Node; Amount : Integer) return Boolean is
     (Head = null
      or else (Head.Value <= Integer'Last - Amount
               and then Head.Value >= Integer'First - Amount
               and then Add_Is_Safe (Head.Next, Amount)))
     with Pre => Amount in -1_000_000 .. 1_000_000,
          Subprogram_Variant => (Structural => Head);

   function Pointwise_Added
     (Before, After : access constant Node; Amount : Integer) return Boolean is
     ((Before = null) = (After = null)
      and then
        (if Before /= null then
           After.Value = Before.Value + Amount
           and then Pointwise_Added (Before.Next, After.Next, Amount)))
     with Subprogram_Variant => (Structural => Before);

   procedure Add_All (Head : access Node; Amount : Integer)
     with Pre => Amount in -1_000_000 .. 1_000_000 -- SPARK-MWI-1 / MWI-1
            and then Length (Head) <= 4_096
            and then Add_Is_Safe (Head, Amount),
          Post => Pointwise_Added (Head'Old, Head, Amount) -- SPARK-MWI-2 / MWI-2
            and then Length (Head) = Length (Head)'Old; -- SPARK-MWI-3 / MWI-3
   -- SPARK-MWI-4 / MWI-4 is the structural traversal variant.
end P_Mutate_While_Iterating;
