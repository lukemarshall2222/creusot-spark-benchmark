package P_Doubly_Linked_List with SPARK_Mode is
   type Node;
   type Node_Access is access Node;
   type Node is record
      Value : Integer;
      Next  : Node_Access;
      Prev  : Node_Access;
   end record;

   type List is record
      Head : Node_Access;
      Tail : Node_Access;
   end record;

   function Empty return List is ((Head => null, Tail => null));

   procedure Append (Target : in out List; Value : Integer);
   -- SPARK-DLL-1 / DLL-1 requires a finite owning forward chain.
   -- SPARK-DLL-2 / DLL-2 requires reciprocal aliases.
   -- SPARK-DLL-3 / DLL-3 requires sequence-preserving append.
   -- SPARK-DLL-4 / DLL-4 requires the ownership checker to accept both links.
end P_Doubly_Linked_List;
